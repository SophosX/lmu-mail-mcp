"""SQLite-Zustand: OAuth-Clients, Verbindungen (grants), Tokens, Sitzungen, Audit, Limits."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any

from . import crypto

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS clients (
    client_id TEXT PRIMARY KEY, info_json TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS grants (
    id TEXT PRIMARY KEY, email TEXT NOT NULL, profile TEXT NOT NULL,
    imap_user TEXT NOT NULL, smtp_user TEXT NOT NULL, sender_name TEXT,
    enc_password BLOB NOT NULL, kind TEXT NOT NULL, client_id TEXT, label TEXT NOT NULL,
    scopes TEXT NOT NULL, created REAL NOT NULL, last_used REAL, expires REAL);
CREATE INDEX IF NOT EXISTS grants_email ON grants(email);
CREATE TABLE IF NOT EXISTS tokens (
    hash TEXT PRIMARY KEY, grant_id TEXT NOT NULL, kind TEXT NOT NULL,
    wrapped BLOB NOT NULL, expires REAL, created REAL NOT NULL, meta TEXT);
CREATE INDEX IF NOT EXISTS tokens_grant ON tokens(grant_id);
CREATE TABLE IF NOT EXISTS pending (
    id TEXT PRIMARY KEY, client_id TEXT NOT NULL, params_json TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    hash TEXT PRIMARY KEY, email TEXT NOT NULL, csrf TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, email TEXT, grant_id TEXT,
    client TEXT, action TEXT NOT NULL, detail TEXT, ok INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS audit_email ON audit(email, ts);
CREATE TABLE IF NOT EXISTS sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, email TEXT NOT NULL, recipients INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, ip TEXT, email TEXT);
CREATE TABLE IF NOT EXISTS blocked (email TEXT PRIMARY KEY, reason TEXT, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS calendars (
    grant_id TEXT PRIMARY KEY, enc_vpn BLOB, vpn_expires REAL, enc_feed BLOB,
    status TEXT, detail TEXT, last_fetch REAL, events INTEGER, updated REAL);
CREATE TABLE IF NOT EXISTS profiles (email TEXT PRIMARY KEY, student_id TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS secrets (
    grant_id TEXT NOT NULL, name TEXT NOT NULL, blob BLOB NOT NULL, updated REAL NOT NULL,
    PRIMARY KEY (grant_id, name));
CREATE TABLE IF NOT EXISTS user_keys (email TEXT PRIMARY KEY, salt BLOB NOT NULL, created REAL);
CREATE TABLE IF NOT EXISTS user_secrets (email TEXT NOT NULL, name TEXT NOT NULL, blob BLOB NOT NULL, updated REAL,
    PRIMARY KEY (email, name));
CREATE TABLE IF NOT EXISTS flags (email TEXT NOT NULL, name TEXT NOT NULL, ts REAL NOT NULL,
    PRIMARY KEY (email, name));
CREATE TABLE IF NOT EXISTS ai_usage (id INTEGER PRIMARY KEY, email TEXT NOT NULL, ts REAL NOT NULL, kind TEXT,
    model TEXT, in_tokens INTEGER, out_tokens INTEGER, cache_read INTEGER, cache_write INTEGER, cost_usd REAL,
    cached INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ai_usage_email_ts ON ai_usage(email, ts);
CREATE TABLE IF NOT EXISTS tg_accounts (
    email TEXT PRIMARY KEY, salt BLOB NOT NULL, enc_session BLOB, tg_user_id INTEGER, tg_name TEXT,
    linked REAL, updated REAL);
CREATE TABLE IF NOT EXISTS tg_chats (
    email TEXT NOT NULL, chat_id INTEGER NOT NULL, title TEXT, kind TEXT, peer_type TEXT, raw_id INTEGER,
    access_hash INTEGER, added REAL, PRIMARY KEY (email, chat_id));
"""


@dataclass
class Grant:
    id: str
    email: str
    profile: str
    imap_user: str
    smtp_user: str
    sender_name: str | None
    enc_password: bytes
    kind: str
    client_id: str | None
    label: str
    scopes: list[str]
    created: float
    last_used: float | None
    expires: float | None


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)

    # -- Hilfen -----------------------------------------------------------
    def _x(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def _one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # -- OAuth-Clients ----------------------------------------------------
    def save_client(self, client_id: str, info_json: str) -> None:
        self._x("INSERT OR REPLACE INTO clients VALUES (?,?,?)", (client_id, info_json, time.time()))

    def get_client(self, client_id: str) -> str | None:
        r = self._one("SELECT info_json FROM clients WHERE client_id=?", (client_id,))
        return r["info_json"] if r else None

    def count_clients(self) -> int:
        return self._one("SELECT COUNT(*) c FROM clients")["c"]

    # -- Ausstehende Autorisierungen ----------------------------------------
    def save_pending(self, pid: str, client_id: str, params_json: str, ttl: int = 900) -> None:
        self._x("INSERT INTO pending VALUES (?,?,?,?)", (pid, client_id, params_json, time.time() + ttl))

    def get_pending(self, pid: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM pending WHERE id=? AND expires>?", (pid, time.time()))

    def delete_pending(self, pid: str) -> None:
        self._x("DELETE FROM pending WHERE id=?", (pid,))

    # -- Verbindungen -------------------------------------------------------
    def create_grant(
        self,
        *,
        email: str,
        profile: str,
        imap_user: str,
        smtp_user: str,
        sender_name: str | None,
        password: str,
        kind: str,
        client_id: str | None,
        label: str,
        scopes: list[str],
        expires: float | None = None,
    ) -> tuple[str, bytes]:
        grant_id = crypto.new_token("g_")[:24]
        data_key = crypto.new_data_key()
        enc = crypto.encrypt_secret(data_key, password, grant_id)
        self._x(
            "INSERT INTO grants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (grant_id, email.lower(), profile, imap_user, smtp_user, sender_name, enc, kind, client_id, label,
             " ".join(scopes), time.time(), None, expires),
        )
        return grant_id, data_key

    def get_grant(self, grant_id: str) -> Grant | None:
        r = self._one("SELECT * FROM grants WHERE id=?", (grant_id,))
        if not r:
            return None
        d = dict(r)
        d["scopes"] = d["scopes"].split()
        return Grant(**d)

    def list_grants(self, email: str | None = None) -> list[Grant]:
        rows = (
            self._all("SELECT * FROM grants WHERE email=? ORDER BY created DESC", (email.lower(),))
            if email
            else self._all("SELECT * FROM grants ORDER BY created DESC")
        )
        out = []
        for r in rows:
            d = dict(r)
            d["scopes"] = d["scopes"].split()
            out.append(Grant(**d))
        return out

    def touch_grant(self, grant_id: str) -> None:
        self._x("UPDATE grants SET last_used=? WHERE id=?", (time.time(), grant_id))

    def set_sender_name(self, grant_id: str, name: str | None) -> None:
        self._x("UPDATE grants SET sender_name=? WHERE id=?", (name, grant_id))

    def delete_grant(self, grant_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM tokens WHERE grant_id=?", (grant_id,))
            self._db.execute("DELETE FROM calendars WHERE grant_id=?", (grant_id,))
            self._db.execute("DELETE FROM secrets WHERE grant_id=?", (grant_id,))
            self._db.execute("DELETE FROM grants WHERE id=?", (grant_id,))

    def delete_user(self, email: str) -> int:
        email = email.lower()
        grants = self.list_grants(email)
        for g in grants:
            self.delete_grant(g.id)
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE email=?", (email,))
            self._db.execute("DELETE FROM profiles WHERE email=?", (email,))
            self._db.execute("DELETE FROM flags WHERE email=?", (email,))
            self._db.execute("DELETE FROM ai_usage WHERE email=?", (email,))
            self._db.execute("DELETE FROM user_secrets WHERE email=?", (email,))
            self._db.execute("DELETE FROM user_keys WHERE email=?", (email,))
            self._db.execute("DELETE FROM tg_accounts WHERE email=?", (email,))
            self._db.execute("DELETE FROM tg_chats WHERE email=?", (email,))
            self._db.execute("DELETE FROM audit WHERE email=?", (email,))
            self._db.execute("DELETE FROM sends WHERE email=?", (email,))
            self._db.execute("DELETE FROM login_failures WHERE email=?", (email,))
        return len(grants)

    # -- Tokens -------------------------------------------------------------
    def add_token(
        self, token: str, grant_id: str, kind: str, data_key: bytes, expires: float | None, meta: dict | None = None
    ) -> None:
        wrapped = crypto.wrap_key(token, kind, data_key, grant_id)
        self._x(
            "INSERT INTO tokens VALUES (?,?,?,?,?,?,?)",
            (crypto.token_hash(token), grant_id, kind, wrapped, expires, time.time(), json.dumps(meta or {})),
        )

    def lookup_token(self, token: str, kinds: tuple[str, ...]) -> sqlite3.Row | None:
        r = self._one("SELECT * FROM tokens WHERE hash=?", (crypto.token_hash(token),))
        if not r or r["kind"] not in kinds:
            return None
        if r["expires"] is not None and r["expires"] < time.time():
            return None
        return r

    def delete_token(self, token: str) -> None:
        self._x("DELETE FROM tokens WHERE hash=?", (crypto.token_hash(token),))

    def delete_tokens_of_kind(self, grant_id: str, kind: str) -> None:
        self._x("DELETE FROM tokens WHERE grant_id=? AND kind=?", (grant_id, kind))

    def unlock_password(self, token: str, kind: str, grant_id: str) -> tuple[bytes, str]:
        """Liefert (Datenschluessel, Klartext-Passwort) - nur mit gueltigem Token moeglich."""
        r = self._one("SELECT wrapped FROM tokens WHERE hash=?", (crypto.token_hash(token),))
        g = self.get_grant(grant_id)
        if not r or not g:
            raise PermissionError("Verbindung nicht gefunden oder widerrufen")
        data_key = crypto.unwrap_key(token, kind, r["wrapped"], grant_id)
        return data_key, crypto.decrypt_secret(data_key, g.enc_password, grant_id)

    # -- Kalender (VPN-Zugang + Feed-Link verschluesselt, Rest nur Status) ----
    CAL_FIELDS = ("enc_vpn", "vpn_expires", "enc_feed", "status", "detail", "last_fetch", "events")

    def get_calendar(self, grant_id: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM calendars WHERE grant_id=?", (grant_id,))

    def save_calendar(self, grant_id: str, **fields: Any) -> None:
        bad = set(fields) - set(self.CAL_FIELDS)
        if bad:
            raise ValueError(f"unbekannte Felder: {bad}")
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO calendars (grant_id, updated) VALUES (?,?)", (grant_id, time.time()))
            if fields:
                cols = ", ".join(f"{k}=?" for k in fields)
                self._db.execute(f"UPDATE calendars SET {cols}, updated=? WHERE grant_id=?",
                                 (*fields.values(), time.time(), grant_id))

    def set_grant_scopes(self, grant_id: str, scopes: list[str]) -> None:
        """Rechte einer Verbindung aendern (auch in allen bestehenden Tokens)."""
        with self._lock:
            self._db.execute("UPDATE grants SET scopes=? WHERE id=?", (" ".join(scopes), grant_id))
            for r in self._db.execute("SELECT hash, meta FROM tokens WHERE grant_id=?", (grant_id,)).fetchall():
                meta = json.loads(r["meta"] or "{}")
                meta["scopes"] = scopes
                self._db.execute("UPDATE tokens SET meta=? WHERE hash=?", (json.dumps(meta), r["hash"]))

    # -- Weitere verschluesselte Geheimnisse einer Verbindung (z. B. Moodle-Token) --
    def get_secret(self, grant_id: str, name: str) -> bytes | None:
        r = self._one("SELECT blob FROM secrets WHERE grant_id=? AND name=?", (grant_id, name))
        return r["blob"] if r else None

    def set_secret(self, grant_id: str, name: str, blob: bytes) -> None:
        self._x("INSERT OR REPLACE INTO secrets VALUES (?,?,?,?)", (grant_id, name, blob, time.time()))

    # -- Telegram (Sitzung verschluesselt mit aus dem LMU-Passwort abgeleitetem Schluessel) --------
    def tg_account(self, email: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM tg_accounts WHERE email=?", (email.lower(),))

    def tg_init(self, email: str, salt: bytes) -> None:
        self._x("INSERT OR IGNORE INTO tg_accounts (email, salt, updated) VALUES (?,?,?)", (email.lower(), salt, time.time()))

    def tg_link(self, email: str, enc_session: bytes, tg_user_id: int, tg_name: str) -> None:
        self._x("UPDATE tg_accounts SET enc_session=?, tg_user_id=?, tg_name=?, linked=?, updated=? WHERE email=?",
                (enc_session, tg_user_id, tg_name, time.time(), time.time(), email.lower()))

    def tg_unlink(self, email: str) -> None:
        with self._lock:
            self._db.execute("UPDATE tg_accounts SET enc_session=NULL, tg_user_id=NULL, tg_name=NULL, updated=? "
                             "WHERE email=?", (time.time(), email.lower()))
            self._db.execute("DELETE FROM tg_chats WHERE email=?", (email.lower(),))

    def tg_chats(self, email: str) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM tg_chats WHERE email=? ORDER BY title", (email.lower(),))

    def tg_set_chats(self, email: str, chats: list[dict]) -> None:
        with self._lock:
            self._db.execute("DELETE FROM tg_chats WHERE email=?", (email.lower(),))
            for c in chats:
                self._db.execute("INSERT INTO tg_chats VALUES (?,?,?,?,?,?,?,?)",
                                 (email.lower(), c["chat_id"], c["title"], c["kind"], c["peer_type"], c["raw_id"],
                                  c["access_hash"], time.time()))

    # -- Personenbezogene Geheimnisse (siehe userkeys.py) ---------------------
    def user_salt(self, email: str) -> bytes | None:
        r = self._one("SELECT salt FROM user_keys WHERE email=?", (email.lower(),))
        return r["salt"] if r else None

    def set_user_salt(self, email: str, salt: bytes) -> None:
        self._x("INSERT OR IGNORE INTO user_keys VALUES (?,?,?)", (email.lower(), salt, time.time()))

    def get_user_secret(self, email: str, name: str) -> bytes | None:
        r = self._one("SELECT blob FROM user_secrets WHERE email=? AND name=?", (email.lower(), name))
        return r["blob"] if r else None

    def set_user_secret(self, email: str, name: str, blob: bytes) -> None:
        self._x("INSERT OR REPLACE INTO user_secrets VALUES (?,?,?,?)", (email.lower(), name, blob, time.time()))

    def delete_user_secret(self, email: str, name: str) -> None:
        self._x("DELETE FROM user_secrets WHERE email=? AND name=?", (email.lower(), name))

    def set_flag(self, email: str, name: str) -> None:
        self._x("INSERT OR REPLACE INTO flags VALUES (?,?,?)", (email.lower(), name, time.time()))

    def get_flag(self, email: str, name: str) -> float | None:
        r = self._one("SELECT ts FROM flags WHERE email=? AND name=?", (email.lower(), name))
        return r["ts"] if r else None

    def delete_flag(self, email: str, name: str) -> None:
        self._x("DELETE FROM flags WHERE email=? AND name=?", (email.lower(), name))

    # -- KI-Verbrauch (fuer Kontingente und spaetere Abrechnung) -------------
    def add_ai_usage(self, email: str, *, kind: str, model: str, in_tokens: int, out_tokens: int, cache_read: int,
                     cache_write: int, cost_usd: float, cached: bool = False) -> None:
        self._x("INSERT INTO ai_usage (email, ts, kind, model, in_tokens, out_tokens, cache_read, cache_write, cost_usd,"
                " cached) VALUES (?,?,?,?,?,?,?,?,?,?)", (email.lower(), time.time(), kind, model, in_tokens,
                                                         out_tokens, cache_read, cache_write, cost_usd, int(cached)))

    def ai_usage_since(self, email: str, since: float) -> dict:
        r = self._one("SELECT COUNT(*) n, COALESCE(SUM(cost_usd),0) cost FROM ai_usage WHERE email=? AND ts>=?",
                      (email.lower(), since))
        return {"answers": r["n"], "cost_usd": round(r["cost"], 4)}

    # -- Profil (Matrikelnummer fuer gefilterte Ergebnislisten) ---------------
    def get_student_id(self, email: str) -> str | None:
        r = self._one("SELECT student_id FROM profiles WHERE email=?", (email.lower(),))
        return r["student_id"] if r else None

    def set_student_id(self, email: str, student_id: str) -> None:
        self._x("INSERT OR REPLACE INTO profiles VALUES (?,?,?)", (email.lower(), student_id, time.time()))

    def count_actions(self, email: str, action: str, since: float) -> int:
        return self._one("SELECT COUNT(*) c FROM audit WHERE email=? AND action=? AND ok=1 AND ts>?",
                         (email.lower(), action, since))["c"]

    # -- Portal-Sitzungen ---------------------------------------------------
    def create_session(self, email: str, ttl: int = 1800) -> tuple[str, str]:
        sid = crypto.new_token()
        csrf = crypto.new_token()
        self._x("INSERT INTO sessions VALUES (?,?,?,?)", (crypto.token_hash(sid), email.lower(), csrf, time.time() + ttl))
        return sid, csrf

    def get_session(self, sid: str | None) -> sqlite3.Row | None:
        if not sid:
            return None
        return self._one("SELECT * FROM sessions WHERE hash=? AND expires>?", (crypto.token_hash(sid), time.time()))

    def delete_session(self, sid: str) -> None:
        self._x("DELETE FROM sessions WHERE hash=?", (crypto.token_hash(sid),))

    # -- Audit / Limits -------------------------------------------------------
    def audit(self, *, email: str | None, grant_id: str | None, client: str | None, action: str, detail: Any = None,
              ok: bool = True) -> None:
        if detail is not None and not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        self._x(
            "INSERT INTO audit (ts,email,grant_id,client,action,detail,ok) VALUES (?,?,?,?,?,?,?)",
            (time.time(), email, grant_id, client, action, (detail or "")[:500], 1 if ok else 0),
        )

    def audit_entries(self, email: str | None = None, limit: int = 50) -> list[sqlite3.Row]:
        if email:
            return self._all("SELECT * FROM audit WHERE email=? ORDER BY id DESC LIMIT ?", (email.lower(), limit))
        return self._all("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))

    def sends_since(self, email: str, since: float) -> int:
        r = self._one("SELECT COALESCE(SUM(1),0) c FROM sends WHERE email=? AND ts>?", (email.lower(), since))
        return r["c"]

    def record_send(self, email: str, recipients: int) -> None:
        self._x("INSERT INTO sends (ts,email,recipients) VALUES (?,?,?)", (time.time(), email.lower(), recipients))

    def record_login_failure(self, ip: str | None, email: str | None) -> None:
        self._x("INSERT INTO login_failures (ts,ip,email) VALUES (?,?,?)", (time.time(), ip, (email or "").lower()))

    def login_failures(self, *, ip: str | None = None, email: str | None = None, window: int = 900) -> int:
        since = time.time() - window
        if ip is not None:
            return self._one("SELECT COUNT(*) c FROM login_failures WHERE ip=? AND ts>?", (ip, since))["c"]
        return self._one("SELECT COUNT(*) c FROM login_failures WHERE email=? AND ts>?", ((email or "").lower(), since))["c"]

    def is_blocked(self, email: str) -> bool:
        return self._one("SELECT 1 FROM blocked WHERE email=?", (email.lower(),)) is not None

    def block(self, email: str, reason: str) -> None:
        self._x("INSERT OR REPLACE INTO blocked VALUES (?,?,?)", (email.lower(), reason, time.time()))

    def unblock(self, email: str) -> None:
        self._x("DELETE FROM blocked WHERE email=?", (email.lower(),))

    # -- Aufraeumen -----------------------------------------------------------
    def cleanup(self, audit_retention_days: int) -> None:
        now = time.time()
        with self._lock:
            self._db.execute("DELETE FROM tokens WHERE expires IS NOT NULL AND expires<?", (now,))
            self._db.execute("DELETE FROM pending WHERE expires<?", (now,))
            self._db.execute("DELETE FROM sessions WHERE expires<?", (now,))
            self._db.execute("DELETE FROM login_failures WHERE ts<?", (now - 86400,))
            self._db.execute("DELETE FROM sends WHERE ts<?", (now - 2 * 86400,))
            self._db.execute("DELETE FROM audit WHERE ts<?", (now - audit_retention_days * 86400,))
            # Verbindungen ohne gueltige Tokens sind tot (z. B. abgelaufener Refresh-Token)
            self._db.execute(
                "DELETE FROM grants WHERE created<? AND id NOT IN (SELECT DISTINCT grant_id FROM tokens)", (now - 3600,)
            )
            self._db.execute("DELETE FROM grants WHERE expires IS NOT NULL AND expires<?", (now,))
            self._db.execute("DELETE FROM calendars WHERE grant_id NOT IN (SELECT id FROM grants)")
            self._db.execute("DELETE FROM secrets WHERE grant_id NOT IN (SELECT id FROM grants)")
            # Registrierte, aber nie genutzte OAuth-Clients nach 7 Tagen entfernen
            self._db.execute(
                "DELETE FROM clients WHERE created<? AND client_id NOT IN "
                "(SELECT DISTINCT client_id FROM grants WHERE client_id IS NOT NULL)",
                (now - 7 * 86400,),
            )

    def stats(self) -> dict:
        return {
            "users": self._one("SELECT COUNT(DISTINCT email) c FROM grants")["c"],
            "grants": self._one("SELECT COUNT(*) c FROM grants")["c"],
            "clients": self.count_clients(),
            "sends_24h": self._one("SELECT COUNT(*) c FROM sends WHERE ts>?", (time.time() - 86400,))["c"],
            "blocked": self._one("SELECT COUNT(*) c FROM blocked")["c"],
        }
