"""Gemeinsamer MWN-Zugang pro Verbindung: VPN-Zugang (LRZ-eduVPN) verwalten und Tunnel kurz aufbauen.

Wird vom Stundenplan (kalender.py) und vom OC-Zugriff (oc.py) genutzt. Pro Verbindung laeuft immer nur ein
Tunnel gleichzeitig (Sperre), insgesamt hoechstens ``max_parallel``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, TypeVar

from . import crypto, mwn, userkeys

log = logging.getLogger("lmu_mail_mcp.zugang")
T = TypeVar("T")


@dataclass
class GrantCtx:
    """Alles, was fuer Zugriffe im Namen einer Verbindung noetig ist (nur waehrend einer Anfrage im Speicher)."""
    grant_id: str
    email: str
    label: str
    data_key: bytes
    login: str
    password: str


class MwnAccess:
    def __init__(self, store, *, profile_id: str, max_parallel: int):
        self.store = store
        self.profile_id = profile_id
        self._locks: dict[str, threading.RLock] = defaultdict(threading.RLock)
        self._sem = threading.BoundedSemaphore(max_parallel)

    def lock(self, key: str) -> threading.RLock:
        """Sperre pro Person (alle Zugaenge einer Person teilen sich VPN-Zugang und Tunnel)."""
        return self._locks[key.lower()]

    def _stored_vpn(self, ctx: GrantCtx) -> mwn.VpnConfig | None:
        raw = userkeys.get(self.store, ctx, "vpn")
        if raw:
            vpn = mwn.VpnConfig.from_json(raw)
            if vpn.expires > time.time() + 86400:
                return vpn
            return None
        # Uebernahme aus dem frueheren Speicher pro Verbindung
        row = self.store.get_calendar(ctx.grant_id)
        if row and row["enc_vpn"] and (row["vpn_expires"] or 0) > time.time() + 86400:
            try:
                vpn = mwn.VpnConfig.from_json(crypto.decrypt_blob(ctx.data_key, row["enc_vpn"], ctx.grant_id, "vpn"))
            except Exception:
                return None
            userkeys.put(self.store, ctx, "vpn", vpn.to_json())
            return vpn
        return None

    def _new_vpn(self, ctx: GrantCtx) -> mwn.VpnConfig:
        tag = userkeys.user_tag(ctx.email)
        try:
            # live_tags = nur die Personen-Kennung -> alte Konfigurationen pro Verbindung werden aufgeraeumt
            vpn = mwn.create_vpn_config(ctx.login, ctx.password, label="Studi", tag=tag,
                                        profile_id=self.profile_id, live_tags={tag})
        except mwn.MwnError as ex:
            self.store.save_calendar(ctx.grant_id, status="Fehler", detail=f"VPN: {str(ex)[:280]}")
            raise
        userkeys.put(self.store, ctx, "vpn", vpn.to_json())
        self.store.save_calendar(ctx.grant_id, vpn_expires=vpn.expires)
        return vpn

    def run(self, ctx: GrantCtx, fn: Callable[[str], T], *, retry: bool = True) -> T:
        """Fuehrt ``fn(tunnel_ip)`` mit aufgebautem Tunnel aus. Kommt durch einen gespeicherten VPN-Zugang nichts
        durch (z. B. im Portal geloescht), wird einmal ein neuer geholt - nur wenn ``retry`` (idempotente Aktionen)."""
        with self.lock(ctx.email):
            vpn = self._stored_vpn(ctx)
            fresh = vpn is None
            if fresh:
                vpn = self._new_vpn(ctx)
            for attempt in (1, 2):
                try:
                    with self._sem, mwn.tunnel("u:" + ctx.email.lower(), vpn) as src:
                        return fn(src)
                except OSError as ex:
                    log.warning("MWN-Zugriff fehlgeschlagen (%s), Versuch %s", type(ex).__name__, attempt)
                    if retry and attempt == 1 and not fresh:
                        vpn, fresh = self._new_vpn(ctx), True
                        continue
                    raise mwn.MwnError("Keine Verbindung ins Uni-Netz durch das LRZ-VPN. Bitte spaeter erneut "
                                       "versuchen.")
            raise mwn.MwnError("MWN-Zugriff fehlgeschlagen.")
