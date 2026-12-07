"""Verschluesselung der LMU-Passwoerter.

Prinzip ("Schluessel liegt beim Client"):
  * Pro Verbindung (grant) wird ein zufaelliger Datenschluessel K erzeugt.
  * Das LMU-Passwort wird mit K (AES-256-GCM) verschluesselt in der DB gespeichert.
  * K selbst wird NUR in "eingewickelter" Form gespeichert - verschluesselt mit einem
    Schluessel, der per HKDF aus dem jeweiligen Token (Access-, Refresh-, API-Token,
    Autorisierungscode) abgeleitet wird. Die Tokens selbst liegen nur als SHA-256-Hash vor.
  => Ein Diebstahl von Datenbank oder Server-Snapshot reicht nicht, um Passwoerter zu
     entschluesseln. Dafuer braucht man zusaetzlich ein gueltiges Token eines Clients.
"""

from __future__ import annotations

import hashlib
import os
import secrets

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_data_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


def _kek(token: str, purpose: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"lmu-mail-mcp/kek/" + purpose.encode()).derive(
        token.encode()
    )


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _open(key: bytes, blob: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad)


def wrap_key(token: str, purpose: str, data_key: bytes, grant_id: str) -> bytes:
    return _seal(_kek(token, purpose), data_key, grant_id.encode())


def unwrap_key(token: str, purpose: str, blob: bytes, grant_id: str) -> bytes:
    return _open(_kek(token, purpose), blob, grant_id.encode())


def encrypt_secret(data_key: bytes, secret: str, grant_id: str) -> bytes:
    return _seal(data_key, secret.encode(), b"pw:" + grant_id.encode())


def decrypt_secret(data_key: bytes, blob: bytes, grant_id: str) -> str:
    return _open(data_key, blob, b"pw:" + grant_id.encode()).decode()


def encrypt_blob(data_key: bytes, plaintext: str, grant_id: str, purpose: str) -> bytes:
    """Weitere Geheimnisse einer Verbindung (VPN-Zugang, Kalender-Link) - gleicher Datenschluessel wie das Passwort."""
    return _seal(data_key, plaintext.encode(), f"{purpose}:{grant_id}".encode())


def decrypt_blob(data_key: bytes, blob: bytes, grant_id: str, purpose: str) -> str:
    return _open(data_key, blob, f"{purpose}:{grant_id}".encode()).decode()
