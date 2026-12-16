"""Stundenplan mit einer anderen Person teilen (z. B. Alexander <-> Peter), ohne das Sicherheitsprinzip aufzugeben.

Problem: Der Stundenplan einer Person laesst sich nur mit ihrem eigenen LMU-Passwort laden (VPN-Zugang und
iCal-Link liegen mit ihrem Personenschluessel verschluesselt). Der Connector einer anderen Person kann ihn also
nicht selbst abrufen.

Loesung (Momentaufnahme, verschluesselt fuer die lesende Person):
  * Jede lesende Person bekommt ein X25519-Schluesselpaar. Der private Schluessel liegt mit ihrem
    Personenschluessel verschluesselt in user_secrets ("kal_share_sk"), der oeffentliche offen in prefs.
  * Immer wenn die teilende Person ihren eigenen Stundenplan laedt (Bot, Web, Kalender-Relay), legt der Dienst
    eine Kopie der Termine ab, verschluesselt mit dem oeffentlichen Schluessel jeder lesenden Person
    (ECIES: X25519 + HKDF-SHA256 + AES-256-GCM).
  * Die lesende Person oeffnet die Kopie waehrend ihrer eigenen Anfrage mit ihrem privaten Schluessel.
  => Datenbank oder Snapshot allein reichen weiterhin nicht zum Lesen. Geteilt werden nur Datum, Uhrzeit,
     Titel, Ort und Status, keine Beschreibungen (Dozierende, Zoom-Links, Notizen).
Freigaben legt der Betreiber an: lmu-mail-admin calendar-share --owner A --viewer B
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import userkeys

log = logging.getLogger("lmu_mail_mcp.kalender_teilen")

SK_NAME = "kal_share_sk"
PK_PREF = "kal_share_pk"
_RAW = serialization.Encoding.Raw


def _pub_bytes(pk: X25519PublicKey) -> bytes:
    return pk.public_bytes(_RAW, serialization.PublicFormat.Raw)


def _derive(shared: bytes, eph_pub: bytes, rcpt_pub: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=eph_pub + rcpt_pub,
                info=b"lmu-mail-mcp/kal-share/v1").derive(shared)


def seal(rcpt_pub: bytes, plaintext: bytes, aad: bytes) -> bytes:
    """Verschluesselt fuer den Inhaber des privaten Schluessels zu rcpt_pub (32 Byte)."""
    eph = X25519PrivateKey.generate()
    eph_pub = _pub_bytes(eph.public_key())
    key = _derive(eph.exchange(X25519PublicKey.from_public_bytes(rcpt_pub)), eph_pub, rcpt_pub)
    nonce = os.urandom(12)
    return eph_pub + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def unseal(sk: X25519PrivateKey, blob: bytes, aad: bytes) -> bytes:
    eph_pub, nonce, ct = blob[:32], blob[32:44], blob[44:]
    key = _derive(sk.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub, _pub_bytes(sk.public_key()))
    return AESGCM(key).decrypt(nonce, ct, aad)


def _aad(owner: str, viewer: str) -> bytes:
    return f"kal-share:{owner.lower()}:{viewer.lower()}".encode()


# --------------------------------------------------------------------------- Schluessel der lesenden Person
def keypair(store, ctx, *, create: bool = True) -> X25519PrivateKey | None:
    """Privater Schluessel der Person (braucht ihr Passwort, also nur waehrend ihrer Anfrage). Fehlt er oder ist er
    nicht mehr zu oeffnen (LMU-Passwort geaendert), wird ein neues Paar angelegt; alte Kopien werden beim naechsten
    Abruf der teilenden Person neu verschluesselt."""
    raw = userkeys.get(store, ctx, SK_NAME)
    pk_hex = store.get_pref(ctx.email, PK_PREF)
    if raw:
        sk = X25519PrivateKey.from_private_bytes(bytes.fromhex(raw))
        if pk_hex == _pub_bytes(sk.public_key()).hex():
            return sk
    if not create:
        return None
    sk = X25519PrivateKey.generate()
    userkeys.put(store, ctx, SK_NAME, sk.private_bytes(_RAW, serialization.PrivateFormat.Raw,
                                                        serialization.NoEncryption()).hex())
    store.set_pref(ctx.email, PK_PREF, _pub_bytes(sk.public_key()).hex())
    log.info("neues Freigabe-Schluesselpaar angelegt")
    return sk


def ensure_viewer_key(store, ctx) -> None:
    """Beim eigenen Abruf: Wer etwas lesen darf, aber noch keinen Schluessel hat, bekommt jetzt einen."""
    if store.calendar_shares(viewer=ctx.email) and not store.get_pref(ctx.email, PK_PREF):
        keypair(store, ctx)


# --------------------------------------------------------------------------- Kopien schreiben / lesen
def _event_dict(e) -> dict:
    def iso(v):
        return v.isoformat() if v is not None else None
    return {"uid": e.uid, "start": iso(e.start), "end": iso(e.end), "all_day": e.all_day, "title": e.title,
            "location": e.location, "status": e.status}


def _event_from(d: dict):
    from .kalender import Event

    def parse(v, all_day):
        if v is None:
            return None
        return dt.date.fromisoformat(v) if all_day and len(v) == 10 else dt.datetime.fromisoformat(v)
    return Event(uid=d.get("uid") or "", start=parse(d["start"], d.get("all_day")),
                 end=parse(d.get("end"), d.get("all_day")), all_day=bool(d.get("all_day")),
                 title=d.get("title") or "(ohne Titel)", location=d.get("location") or "", description="",
                 status=d.get("status") or "")


def publish(store, owner: str, events: list, fetched: float) -> int:
    """Legt fuer jede lesende Person (mit Schluessel) eine verschluesselte Kopie an, wenn sich der Stand geaendert
    hat. Liefert die Zahl der geschriebenen Kopien."""
    written = 0
    payload = None
    for sh in store.calendar_shares(owner=owner):
        viewer = sh["viewer"]
        pk_hex = store.get_pref(viewer, PK_PREF)
        if not pk_hex:
            continue
        snap = store.get_calendar_snapshot(owner, viewer)
        if snap and snap["fetched"] == fetched and snap["pk"] == pk_hex:
            continue
        if payload is None:
            payload = json.dumps({"fetched": fetched, "events": [_event_dict(e) for e in events]},
                                 ensure_ascii=False).encode()
        store.save_calendar_snapshot(owner, viewer, fetched, pk_hex, seal(bytes.fromhex(pk_hex), payload,
                                                                         _aad(owner, viewer)))
        written += 1
    return written


class NotYet(Exception):
    """Noch keine lesbare Kopie (z. B. Schluessel gerade erst angelegt)."""


def read(store, ctx, owner: str) -> tuple[list, float]:
    sk = keypair(store, ctx)
    snap = store.get_calendar_snapshot(owner, ctx.email)
    if not snap or snap["pk"] != _pub_bytes(sk.public_key()).hex():
        raise NotYet()
    data = json.loads(unseal(sk, snap["blob"], _aad(owner, ctx.email)))
    return [_event_from(d) for d in data["events"]], float(data["fetched"])


def resolve(store, viewer: str, person: str) -> dict | None:
    """Findet unter den Freigaben fuer viewer die gemeinte Person (E-Mail, Kennung oder Name, auch Teil davon)."""
    p = person.strip().lower()
    shares = store.calendar_shares(viewer=viewer)
    for sh in shares:
        if p in (sh["owner"], sh["owner"].split("@")[0]):
            return sh
    hits = [sh for sh in shares if sh["owner_name"] and all(w in sh["owner_name"].lower() for w in p.split())]
    return hits[0] if len(hits) == 1 else None


def snapshot_age_text(fetched: float) -> str:
    mins = int((time.time() - fetched) / 60)
    return f"{mins} min" if mins < 120 else f"{mins // 60} h"
