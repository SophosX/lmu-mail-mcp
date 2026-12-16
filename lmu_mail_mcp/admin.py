"""Verwaltung fuer den Betreiber:  lmu-mail-admin <befehl>

  stats                         Kennzahlen
  grants [--email X]            Verbindungen auflisten
  revoke GRANT_ID               Verbindung widerrufen
  set-scopes GRANT_ID [--scopes a,b] [--reason TEXT]   Rechte einer Verbindung aendern (Standard: alle)
  delete-user EMAIL             Alle Daten einer Person loeschen
  block EMAIL [--reason ..]     Person sperren (alle Tokens werden sofort ungueltig)
  unblock EMAIL
  audit [--email X] [-n 50]     Zugriffsprotokoll
  create-key --email X [...]    API-Schluessel erstellen (fragt Passwort verdeckt ab)
  health [--notify]             Selbsttest (lokal, oeffentlich, LRZ-Server); optional ntfy-Alarm
  calendar-shares               Geteilte Stundenplaene auflisten
  calendar-share --owner A --viewer B [--name N] [--reason ..]   A teilt Stundenplan mit B (N = Anzeigename von A)
  calendar-unshare --owner A --viewer B [--reason ..]            Freigabe und Kopie entfernen
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import pwd
import socket
import ssl
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import mailbox as mb
from .config import ALL_SCOPES, PROFILES, SCOPE_READ, load_config, profile_for_email
from .store import Store

SERVICE_USER = "lmumail"
STATE_FILE = Path("/var/lib/lmu-mail-mcp/health.json")
NTFY_FILE = Path("/etc/lmu-mail-mcp/ntfy.json")  # {"url": ..., "topic": ..., "token": ...}


def _fix_ownership(db_path: str) -> None:
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam(SERVICE_USER)
    except KeyError:
        return
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.chown(p, pw.pw_uid, pw.pw_gid)
    if STATE_FILE.exists():
        os.chown(STATE_FILE, pw.pw_uid, pw.pw_gid)


def _ts(t):
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


def cmd_stats(store, cfg, args):
    print(json.dumps(store.stats(), indent=2))


def cmd_grants(store, cfg, args):
    for g in store.list_grants(args.email):
        print(f"{g.id}  {g.email:35} {g.kind:6} {' '.join(g.scopes):35} erstellt {_ts(g.created)}  "
              f"genutzt {_ts(g.last_used)}  {g.label}")


def cmd_revoke(store, cfg, args):
    g = store.get_grant(args.grant_id)
    if not g:
        sys.exit("Unbekannte Verbindung")
    store.delete_grant(g.id)
    store.audit(email=g.email, grant_id=g.id, client="Admin", action="revoked_by_admin")
    print(f"Widerrufen: {g.id} ({g.email}, {g.label})")


def cmd_delete_user(store, cfg, args):
    print(f"{store.delete_user(args.email)} Verbindung(en) und alle Daten von {args.email} geloescht.")


def cmd_block(store, cfg, args):
    store.block(args.email, args.reason or "")
    print(f"Gesperrt: {args.email}")


def cmd_unblock(store, cfg, args):
    store.unblock(args.email)
    print(f"Entsperrt: {args.email}")


def cmd_audit(store, cfg, args):
    for a in reversed(store.audit_entries(args.email, args.n)):
        print(f"{_ts(a['ts'])}  {'OK ' if a['ok'] else 'ERR'} {a['email'] or '-':32} {a['action']:18} "
              f"{(a['client'] or '')[:30]:30} {a['detail'] or ''}")


def cmd_create_key(store, cfg, args):
    from .web import create_api_key
    email = args.email.strip().lower()
    profile = profile_for_email(email)
    if not profile:
        sys.exit("Keine unterstuetzte LMU-Adresse")
    password = os.environ.get("LMU_MAIL_PASSWORD") or getpass.getpass(f"LMU-Passwort fuer {email}: ")
    try:
        imap_user, smtp_user, sender = mb.verify_credentials(profile, email, args.kennung, password)
    except mb.AuthFailed as e:
        sys.exit(f"Anmeldung fehlgeschlagen: {e}")
    scopes = [s for s in ALL_SCOPES if s in set(args.scopes.split(",")) | {SCOPE_READ}]
    acct = {"email": email, "profile": profile.key, "imap_user": imap_user, "smtp_user": smtp_user,
            "sender_name": sender, "password": password}
    key = create_api_key(store, acct, args.label, scopes, args.days)
    store.audit(email=email, grant_id=None, client="Admin", action="apikey_created",
                detail={"label": args.label, "scopes": scopes, "days": args.days})
    print(f"Anmeldung ok (IMAP-Benutzer {imap_user}, Absendername: {sender or '-'})")
    print(f"Rechte: {', '.join(scopes)}  gueltig {args.days} Tage")
    if args.claude_code:
        url = f"http://{cfg.listen_host}:{cfg.listen_port}/mcp"
        subprocess.run(["claude", "mcp", "remove", "--scope", "user", args.claude_code_name],
                       capture_output=True, check=False)
        r = subprocess.run(["claude", "mcp", "add", "--scope", "user", "--transport", "http", args.claude_code_name,
                            url, "--header", f"Authorization: Bearer {key}"], capture_output=True, text=True)
        if r.returncode != 0:
            print("Claude-Code-Registrierung fehlgeschlagen:", r.stderr.strip())
            print(f"API-Schluessel (nur jetzt sichtbar): {key}")
        else:
            print(f"In Claude Code als MCP-Server '{args.claude_code_name}' eingetragen ({url}).")
            print("Der Schluessel wurde nicht angezeigt; er steht nur in der Claude-Code-Konfiguration.")
    else:
        print(f"API-Schluessel (nur jetzt sichtbar): {key}")


def _http_ok(url: str, timeout: int = 10) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200, f"HTTP {r.status}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _tls_ok(host: str, port: int) -> tuple[bool, str]:
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=10) as s, ctx.wrap_socket(s, server_hostname=host) as t:
            exp = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
            days = int((exp - dt.datetime.now().timestamp()) / 86400)
            return True, f"TLS ok, Zertifikat noch {days} Tage"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _smtp_ok(host: str, port: int) -> tuple[bool, str]:
    import smtplib
    try:
        with smtplib.SMTP(host, port, timeout=15) as s:
            s.ehlo()
            s.starttls(context=ssl.create_default_context())
            return True, "STARTTLS ok"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _helper_ok():
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(20)
            s.connect("/run/lmu-wg-helper.sock")
            s.sendall(b'{"action": "reap"}\n')
            ok = json.loads(s.makefile().readline() or "{}").get("ok")
        return (bool(ok), "antwortet" if ok else "Fehler")
    except Exception as e:  # noqa: BLE001
        return (False, str(e)[:80])


def cmd_health(store, cfg, args):
    checks = {
        "lokal /healthz": _http_ok(f"http://{cfg.listen_host}:{cfg.listen_port}/healthz"),
        "oeffentlich /healthz": _http_ok(cfg.public_url.rstrip("/") + "/healthz"),
        "oeffentlich TLS": _tls_ok(cfg.hostname, 443),
    }
    try:
        st = json.loads(urllib.request.urlopen("http://127.0.0.1:8096/status", timeout=10).read())
        checks["Embedding-Dienst"] = (True, f"{st.get('chunks')} Abschnitte, offen {st.get('pending')}")
    except Exception as e:  # noqa: BLE001
        checks["Embedding-Dienst"] = (False, str(e)[:60])
    if cfg.enable_calendar:
        checks["VPN-Helfer (Socket)"] = _helper_ok()
        checks["LRZ eduVPN-Portal"] = _tls_ok("lmu.eduvpn.lrz.de", 443)
    for p in PROFILES.values():
        if cfg.profile_allowed(p):
            checks[f"IMAP {p.imap_host}"] = _tls_ok(p.imap_host, p.imap_port)
            checks[f"SMTP {p.smtp_host}"] = _smtp_ok(p.smtp_host, p.smtp_port)
    failed = [k for k, (ok, _) in checks.items() if not ok]
    for k, (ok, msg) in checks.items():
        print(f"{'OK  ' if ok else 'FAIL'} {k:28} {msg}")
    tls = checks["oeffentlich TLS"]
    if tls[0] and "noch" in tls[1]:
        days = int(tls[1].split("noch ")[1].split()[0])
        if days < 14:
            failed.append(f"Zertifikat laeuft in {days} Tagen ab")
    prev = {}
    if STATE_FILE.exists():
        try:
            prev = json.loads(STATE_FILE.read_text())
        except Exception:
            prev = {}
    state = {"failed": failed, "ts": dt.datetime.now().isoformat()}
    STATE_FILE.write_text(json.dumps(state))
    if args.notify and NTFY_FILE.exists() and sorted(failed) != sorted(prev.get("failed", [])):
        n = json.loads(NTFY_FILE.read_text())
        title = "LMU-Mail-MCP: Stoerung" if failed else "LMU-Mail-MCP: wieder ok"
        msg = ("Fehlgeschlagen: " + ", ".join(failed)) if failed else "Alle Pruefungen erfolgreich."
        req = urllib.request.Request(f"{n['url'].rstrip('/')}/{n['topic']}", data=msg.encode(), method="POST",
                                     headers={"Title": title, "Priority": "high" if failed else "default",
                                              "Tags": "warning" if failed else "white_check_mark",
                                              **({"Authorization": f"Bearer {n['token']}"} if n.get("token") else {})})
        try:
            urllib.request.urlopen(req, timeout=10)
        except Exception as e:
            print("ntfy fehlgeschlagen:", e)
    sys.exit(1 if failed else 0)


def cmd_set_scopes(store, cfg, args):
    g = store.get_grant(args.grant_id)
    if not g:
        sys.exit("Unbekannte Verbindung")
    scopes = [x for x in ALL_SCOPES if x in set(args.scopes.split(",")) | {SCOPE_READ}]
    store.set_grant_scopes(g.id, scopes)
    store.audit(email=g.email, grant_id=g.id, client="Admin", action="scopes_changed_by_admin",
                detail={"from": g.scopes, "to": scopes, "reason": args.reason or ""})
    print(f"{g.id} ({g.email}, {g.label}): {' '.join(g.scopes)}  ->  {' '.join(scopes)}")


def cmd_calendar_shares(store, cfg, args):
    rows = store.calendar_shares()
    if not rows:
        print("Keine Freigaben.")
    for r in rows:
        snap = store.get_calendar_snapshot(r["owner"], r["viewer"])
        key = "ja" if store.get_pref(r["viewer"], "kal_share_pk") else "noch nicht"
        print(f"{r['owner']:<32} -> {r['viewer']:<32} Name: {r['owner_name'] or '-':<20} seit {_ts(r['created'])}  "
              f"Schluessel Lesende: {key:<10} Kopie: {_ts(snap['fetched']) if snap else '-'}")


def _known_user(store, email):
    if not store.list_grants(email):
        sys.exit(f"Unbekannte Person (keine Verbindung): {email}")


def cmd_calendar_share(store, cfg, args):
    owner, viewer = args.owner.strip().lower(), args.viewer.strip().lower()
    if owner == viewer:
        sys.exit("owner und viewer sind gleich")
    _known_user(store, owner)
    _known_user(store, viewer)
    name = args.name or next((g.sender_name for g in store.list_grants(owner) if g.sender_name), None)
    store.add_calendar_share(owner, viewer, name)
    store.audit(email=owner, grant_id=None, client="Admin", action="calendar_shared_by_admin",
                detail={"viewer": viewer, "name": name, "reason": args.reason or ""})
    print(f"{owner} ({name or '-'}) teilt den Stundenplan jetzt mit {viewer}. Die Kopie entsteht beim naechsten "
          f"eigenen Abruf von {owner}, sobald {viewer} einmal den Stundenplan genutzt hat (Schluessel).")


def cmd_calendar_unshare(store, cfg, args):
    owner, viewer = args.owner.strip().lower(), args.viewer.strip().lower()
    n = store.remove_calendar_share(owner, viewer)
    if n:
        store.audit(email=owner, grant_id=None, client="Admin", action="calendar_unshared_by_admin",
                    detail={"viewer": viewer, "reason": args.reason or ""})
    print("entfernt" if n else "keine solche Freigabe")


def main():
    p = argparse.ArgumentParser(prog="lmu-mail-admin", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    s = sub.add_parser("grants"); s.add_argument("--email")
    s = sub.add_parser("revoke"); s.add_argument("grant_id")
    s = sub.add_parser("set-scopes"); s.add_argument("grant_id")
    s.add_argument("--scopes", default=",".join(ALL_SCOPES)); s.add_argument("--reason")
    s = sub.add_parser("delete-user"); s.add_argument("email")
    s = sub.add_parser("block"); s.add_argument("email"); s.add_argument("--reason")
    s = sub.add_parser("unblock"); s.add_argument("email")
    s = sub.add_parser("audit"); s.add_argument("--email"); s.add_argument("-n", type=int, default=50)
    s = sub.add_parser("create-key")
    s.add_argument("--email", required=True)
    s.add_argument("--kennung")
    s.add_argument("--label", default="Admin-Schluessel")
    s.add_argument("--scopes", default=",".join(ALL_SCOPES), help="kommagetrennt, z. B. mail:read,mail:organize")
    s.add_argument("--days", type=int, default=365)
    s.add_argument("--claude-code", action="store_true", help="direkt in Claude Code (root, user scope) eintragen")
    s.add_argument("--claude-code-name", default="lmu-mail")
    s = sub.add_parser("health"); s.add_argument("--notify", action="store_true")
    sub.add_parser("calendar-shares")
    s = sub.add_parser("calendar-share"); s.add_argument("--owner", required=True); s.add_argument("--viewer", required=True)
    s.add_argument("--name"); s.add_argument("--reason")
    s = sub.add_parser("calendar-unshare"); s.add_argument("--owner", required=True)
    s.add_argument("--viewer", required=True); s.add_argument("--reason")
    args = p.parse_args()

    cfg = load_config()
    store = Store(cfg.db_path)
    try:
        {"stats": cmd_stats, "grants": cmd_grants, "revoke": cmd_revoke, "set-scopes": cmd_set_scopes, "delete-user": cmd_delete_user,
         "block": cmd_block, "unblock": cmd_unblock, "audit": cmd_audit, "create-key": cmd_create_key,
         "health": cmd_health, "calendar-shares": cmd_calendar_shares, "calendar-share": cmd_calendar_share,
         "calendar-unshare": cmd_calendar_unshare}[args.cmd](store, cfg, args)
    finally:
        _fix_ownership(cfg.db_path)


if __name__ == "__main__":
    main()
