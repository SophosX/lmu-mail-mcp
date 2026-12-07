"""Personenbezogene Geheimnisse (VPN-Zugang, Moodle-Token, iCal-Link) - fuer alle Zugaenge einer Person gemeinsam.

Schluessel = scrypt(LMU-Passwort, Salz pro Person). Jeder Zugang (Bot-Verbindung, Web-Sitzung) kennt das Passwort
nur waehrend einer Anfrage (es liegt je Zugang verschluesselt, Schluessel im Token) und kann daraus den
Personenschluessel ableiten. Vorteil: ein LRZ-VPN-Platz und ein Moodle-Token pro Person statt pro Zugang.
Aendert sich das LMU-Passwort, lassen sich alte Geheimnisse nicht mehr oeffnen -> werden neu geholt.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time

from . import crypto

_CACHE: dict[tuple[str, str], tuple[float, bytes]] = {}
_LOCK = threading.Lock()
_TTL = 600


def user_tag(email: str) -> str:
    """Kurze, stabile Kennung einer Person (fuer VPN-Konfigurationsnamen und Tunnelnamen)."""
    return hashlib.sha256(email.lower().encode()).hexdigest()[:6]


def user_key(store, email: str, password: str) -> bytes:
    email = email.lower()
    fp = hashlib.sha256((email + "\0" + password).encode()).hexdigest()
    now = time.time()
    with _LOCK:
        c = _CACHE.get((email, fp))
        if c and now - c[0] < _TTL:
            return c[1]
    salt = store.user_salt(email)
    if salt is None:
        salt = os.urandom(16)
        store.set_user_salt(email, salt)
        salt = store.user_salt(email)          # bei gleichzeitigem Anlegen gewinnt der erste
    key = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=128 * 1024 * 1024, dklen=32)
    with _LOCK:
        for k in [k for k, v in _CACHE.items() if now - v[0] > _TTL]:
            _CACHE.pop(k, None)
        _CACHE[(email, fp)] = (now, key)
    return key


def get(store, ctx, name: str) -> str | None:
    blob = store.get_user_secret(ctx.email, name)
    if not blob:
        return None
    try:
        return crypto.decrypt_blob(user_key(store, ctx.email, ctx.password), blob, ctx.email.lower(), "u:" + name)
    except Exception:
        return None          # z. B. LMU-Passwort geaendert -> neu holen


def put(store, ctx, name: str, value: str) -> None:
    key = user_key(store, ctx.email, ctx.password)
    store.set_user_secret(ctx.email, name, crypto.encrypt_blob(key, value, ctx.email.lower(), "u:" + name))


def delete(store, email: str, name: str) -> None:
    store.delete_user_secret(email, name)
