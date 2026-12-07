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

from . import crypto, mwn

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

    def lock(self, grant_id: str) -> threading.RLock:
        return self._locks[grant_id]

    def _stored_vpn(self, ctx: GrantCtx) -> mwn.VpnConfig | None:
        row = self.store.get_calendar(ctx.grant_id)
        if row and row["enc_vpn"] and (row["vpn_expires"] or 0) > time.time() + 86400:
            return mwn.VpnConfig.from_json(crypto.decrypt_blob(ctx.data_key, row["enc_vpn"], ctx.grant_id, "vpn"))
        return None

    def _new_vpn(self, ctx: GrantCtx) -> mwn.VpnConfig:
        try:
            vpn = mwn.create_vpn_config(ctx.login, ctx.password, label=ctx.label, tag=ctx.grant_id[2:8],
                                        profile_id=self.profile_id,
                                        live_tags={g.id[2:8] for g in self.store.list_grants(ctx.email)})
        except mwn.MwnError as ex:
            self.store.save_calendar(ctx.grant_id, status="Fehler", detail=f"VPN: {str(ex)[:280]}")
            raise
        self.store.save_calendar(ctx.grant_id, enc_vpn=crypto.encrypt_blob(ctx.data_key, vpn.to_json(),
                                                                           ctx.grant_id, "vpn"),
                                 vpn_expires=vpn.expires)
        return vpn

    def run(self, ctx: GrantCtx, fn: Callable[[str], T], *, retry: bool = True) -> T:
        """Fuehrt ``fn(tunnel_ip)`` mit aufgebautem Tunnel aus. Kommt durch einen gespeicherten VPN-Zugang nichts
        durch (z. B. im Portal geloescht), wird einmal ein neuer geholt - nur wenn ``retry`` (idempotente Aktionen)."""
        with self.lock(ctx.grant_id):
            vpn = self._stored_vpn(ctx)
            fresh = vpn is None
            if fresh:
                vpn = self._new_vpn(ctx)
            for attempt in (1, 2):
                try:
                    with self._sem, mwn.tunnel(ctx.grant_id, vpn) as src:
                        return fn(src)
                except OSError as ex:
                    log.warning("MWN-Zugriff fehlgeschlagen (%s), Versuch %s", type(ex).__name__, attempt)
                    if retry and attempt == 1 and not fresh:
                        vpn, fresh = self._new_vpn(ctx), True
                        continue
                    raise mwn.MwnError("Keine Verbindung ins Uni-Netz durch das LRZ-VPN. Bitte spaeter erneut "
                                       "versuchen.")
            raise mwn.MwnError("MWN-Zugriff fehlgeschlagen.")
