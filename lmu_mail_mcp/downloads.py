"""Kurzlebige Download-Links fuer Dateien aus OC und Med.Moodle.

Die Datei wird beim Tool-Aufruf (mit den Zugangsdaten der Verbindung) geladen und nur im Arbeitsspeicher gehalten.
Der Link enthaelt ein zufaelliges, nicht erratbares Token, gilt ``ttl`` Sekunden und hoechstens ``max_hits`` Abrufe.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass


@dataclass
class Item:
    filename: str
    content_type: str
    data: bytes
    expires: float
    hits_left: int
    email: str
    grant_id: str


class DownloadCache:
    def __init__(self, ttl: int = 1800, max_hits: int = 5, max_total_mb: int = 300):
        self.ttl = ttl
        self.max_hits = max_hits
        self.max_total = max_total_mb * 1024 * 1024
        self._items: dict[str, Item] = {}
        self._lock = threading.Lock()

    def _prune(self) -> None:
        now = time.time()
        for k in [k for k, v in self._items.items() if v.expires < now or v.hits_left <= 0]:
            del self._items[k]
        total = sum(len(v.data) for v in self._items.values())
        for k, v in sorted(self._items.items(), key=lambda kv: kv[1].expires):
            if total <= self.max_total:
                break
            total -= len(v.data)
            del self._items[k]

    def put(self, *, filename: str, content_type: str, data: bytes, email: str, grant_id: str) -> tuple[str, float]:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._prune()
            expires = time.time() + self.ttl
            self._items[token] = Item(filename, content_type or "application/octet-stream", data, expires,
                                      self.max_hits, email, grant_id)
        return token, expires

    def take(self, token: str) -> Item | None:
        with self._lock:
            self._prune()
            it = self._items.get(token)
            if not it:
                return None
            it.hits_left -= 1
            return it

    def drop_grant(self, grant_id: str) -> None:
        with self._lock:
            for k in [k for k, v in self._items.items() if v.grant_id == grant_id]:
                del self._items[k]
