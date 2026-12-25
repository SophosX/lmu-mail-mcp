"""Nicht oeffentliche Kursvideos: Anmeldung bei opencast.lmu.de (Tobira) im Namen der Person.

Viele Vorlesungen sind nur fuer angemeldete LMU-Angehoerige sichtbar. Die Anmeldung laeuft ueber denselben LMU-Login
(Shibboleth) wie bei Moodle und OC; die Sitzung (Cookies) bleibt hoechstens 30 Minuten im Arbeitsspeicher.

* ``check``: prueft mit dem Zugang der Person, welche Videos sie sehen darf, und merkt sich Metadaten + Ergebnis.
* ``fetch_pending``: laedt eingereihte Videos in den Eingangsordner. Das macht der Server und nicht der
  Hintergrund-Dienst, weil nur waehrend einer Anfrage (und des daraus gestarteten Jobs) Zugangsdaten vorhanden sind.
  Je Datei gibt es ein kurzlebiges Token (JWT, 30 s) - es muss nur beim Start des Downloads gueltig sein.
  Transkribiert und geloescht wird danach wie gewohnt im Dienst ``lmu-video-worker``.

Sichtbarkeit: Transkripte und Folien solcher Videos sehen nur Personen, deren eigener Opencast-Zugang das Video
freigibt. In der Wissensbasis liegen sie unter ``video-login:<Gruppe>``; eine Gruppe sind alle Videos mit genau
derselben Rechteliste.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from . import mwn
from . import video as vd

log = logging.getLogger("lmu_mail_mcp.opencast")

IDP = "https://lmuidp.lrz.de/idp/shibboleth"
SESSION_TTL_S = 30 * 60
RECHECK_NO_S = 86400               # "kein Zugriff" nach einem Tag neu pruefen
BATCH = 12
MIN_FREE_BYTES = 20 * 10 ** 9      # so viel Platte bleibt immer frei
_FIELDS = vd.EVENT_FIELDS.replace("isLive ", "isLive readRoles hasPassword ", 1)


class OpencastError(vd.VideoError):
    pass


def user_key(email: str) -> str:
    return hashlib.sha256(("opencast:" + email.lower()).encode()).hexdigest()[:32]


def acl_group(roles: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(set(roles))).encode()).hexdigest()[:12]


class OpencastService:
    def __init__(self, db: vd.VideoDB, inbox: str | Path, *, max_bytes: int = 25 * 10 ** 9, slides: bool = True,
                 wissen=None, web=None):
        self.db = db
        self.web = web                          # h5p.MoodleWeb fuer Videos aus interaktiven Lektionen
        self.wissen = wissen
        self.inbox = Path(inbox)
        self.max_bytes = max_bytes
        self.slides = slides
        self._sess: dict[str, tuple[mwn.Http, float]] = {}
        self._locks: dict[str, threading.RLock] = defaultdict(threading.RLock)

    # -- Sitzung
    def _login(self, ctx) -> mwn.Http:
        h = mwn.Http()
        start = (f"{vd.TOBIRA}/Shibboleth.sso/Login?entityID=" + urllib.parse.quote(IDP, safe="")
                 + "&target=" + urllib.parse.quote(f"{vd.TOBIRA}/~login", safe=""))
        try:
            r = mwn.saml_login(h, h.get(start), ctx.login, ctx.password,
                               lambda x: x.url.startswith(vd.TOBIRA) and "SAMLResponse" not in x.text)
            log.info("Opencast-Anmeldung: HTTP %s, %s, %d Cookies", r.status, urllib.parse.urlsplit(r.url).path,
                     len(h.jar))
        except mwn.MwnError as ex:
            raise OpencastError(f"Anmeldung bei Opencast fehlgeschlagen: {str(ex)[:200]}")
        except (OSError, urllib.error.URLError) as ex:
            raise OpencastError(f"Opencast gerade nicht erreichbar ({type(ex).__name__}).")
        return h

    def _post(self, h: mwn.Http, query: str, variables: dict | None) -> dict:
        req = urllib.request.Request(vd.GRAPHQL, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with h.opener.open(req, timeout=40) as r:
                if not r.geturl().startswith(vd.GRAPHQL):       # Umleitung zum Login = Sitzung abgelaufen
                    return {}
                res = json.loads(r.read(10 * 1024 * 1024))
        except urllib.error.HTTPError as ex:
            if ex.code in (401, 403):
                return {}
            raise OpencastError(f"Opencast antwortet mit HTTP {ex.code}.")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as ex:
            raise OpencastError(f"Opencast gerade nicht erreichbar ({type(ex).__name__}).")
        if res.get("errors") and not res.get("data"):
            raise OpencastError("Opencast meldet: " + str(res["errors"][0].get("message", ""))[:200])
        return res.get("data") or {}

    def graphql(self, ctx, query: str, variables: dict | None = None) -> dict:
        """Abfrage als angemeldete Person; ``query`` ohne aeussere Klammern. Abgelaufene Sitzung -> einmal neu anmelden."""
        head = "query($events: [String!]!)" if variables and "events" in variables else "query"
        q = f"{head} {{ me: currentUser {{ username }} {query} }}"
        email = ctx.email.lower()
        with self._locks[email]:
            for attempt in (1, 2):
                s = self._sess.get(email)
                if attempt == 2 or not s or time.time() - s[1] > SESSION_TTL_S:
                    s = (self._login(ctx), time.time())
                    self._sess[email] = s
                data = self._post(s[0], q, variables)
                if data.get("me"):
                    return data
            self._sess.pop(email, None)
            raise OpencastError("Opencast hat die LMU-Anmeldung nicht uebernommen (keine angemeldete Sitzung).")

    # -- Zugriff pruefen
    def check(self, ctx, refs: list[tuple[str, str]]) -> dict[tuple[str, str], str | None]:
        """Videos mit dem Zugang der Person nachschlagen und merken. refs wie vd.parse_ref (("oc", uuid) oder
        ("key", tobira-key)). -> {ref: oc_id, wenn die Person es sehen darf, sonst None}"""
        out: dict[tuple[str, str], str | None] = {}
        user = user_key(ctx.email)
        refs = [r for r in dict.fromkeys(refs) if r[0] in ("oc", "key") and vd.valid_id(r[1])]
        for a in range(0, len(refs), BATCH):
            part = refs[a:a + BATCH]
            q = " ".join(f'e{i}: eventByOpencastId(id: "{v}") {{ {_FIELDS} }}' if k == "oc" else
                         f'e{i}: eventById(id: "ev{v}") {{ {_FIELDS} }}' for i, (k, v) in enumerate(part))
            data = self.graphql(ctx, q)
            for i, ref in enumerate(part):
                e = data.get(f"e{i}")
                ev = vd.parse_event(e, ref)
                ok = ev["status"] == "ok" and bool(ev["tracks"])
                if ok:
                    roles = e.get("readRoles") or []
                    if "ROLE_ANONYMOUS" not in roles:
                        ev["read_group"] = acl_group(roles)
                    self._save(ev)
                    out[ref] = ev["oc_id"]
                    self.db.set_access(user, ev["oc_id"], True)
                else:
                    out[ref] = None
                    self.db.set_access(user, ref[1] if ref[0] == "oc" else "key:" + ref[1], False)
        return out

    def _save(self, ev: dict) -> None:
        """Metadaten merken; hat sich die Freigabe geaendert, zieht ein vorhandenes Transkript im Index mit um."""
        old = self.db.video(ev["oc_id"])
        before = vd.scope_of(old) if old is not None else None
        self.db.save_event(ev)
        new = self.db.video(ev["oc_id"])
        if self.wissen is not None and new["status"] == "done" and before != vd.scope_of(new):
            vd.drop_transcript_index(self.wissen, ev["oc_id"])
            vd.index_video(self.wissen, self.db, ev["oc_id"])

    def due(self, ctx) -> list[str]:
        """Bestaetigte Zugriffe, die bald ablaufen."""
        return self.db.access_due(user_key(ctx.email))

    def known(self, ctx, oc_id: str) -> bool | None:
        """Gemerktes Ergebnis: True/False, None = (erneut) pruefen."""
        if vd.is_h5p(oc_id):
            return True
        a = self.db.access(user_key(ctx.email), oc_id)
        if a is None or time.time() - a["checked"] > (vd.ACCESS_MAX_AGE_S if a["ok"] else RECHECK_NO_S):
            return None
        return bool(a["ok"])

    def groups(self, ctx) -> list[str]:
        """Bereiche der Wissensbasis mit Transkripten, die diese Person sehen darf."""
        return [vd.LOGIN_PREFIX + vd.H5P_GROUP] + [vd.LOGIN_PREFIX + g for g in self.db.access_groups(user_key(ctx.email))]

    # -- Laden
    def pending(self, ctx) -> list:
        return self.db.pending_fetch(user_key(ctx.email))

    def _token(self, ctx, oc_id: str) -> dict:
        data = self.graphql(ctx, "t: eventReadJwts(events: $events) { event jwt }", {"events": [oc_id]})
        jwt = next((t["jwt"] for t in data.get("t") or [] if t.get("event") == oc_id), None)
        if not jwt:
            raise OpencastError("Videodatei nicht abrufbar (keine Freigabe von Opencast).")
        return {"Authorization": f"Bearer {jwt}"}

    def add_h5p(self, ctx, cmid: int, url: str, name: str) -> list[str]:
        """Interaktive Lektion oeffnen und ihre Videos eintragen. -> Kennungen (auch von Opencast-Videos darin)"""
        from . import h5p
        d = h5p.fetch(self.web, ctx, url, with_images=False)
        ids = [r[1] for r in map(vd.parse_ref, d["videos"]) if r and r[0] == "oc"]
        if ids:
            self.check(ctx, [("oc", x) for x in ids])
            ids = [x for x in ids if self.db.video(x) is not None]
        for i, uri in enumerate(h5p.media_files(self.web, d["videos"])):
            oc = f"{vd.H5P_PREFIX}{cmid}" + (f"-{i + 1}" if i else "")
            old = self.db.video(oc)
            self.db.save_event({"status": "ok", "oc_id": oc, "title": name or d["title"], "read_group": vd.H5P_GROUP,
                                "duration_ms": old["duration_ms"] if old else 0,
                                "tracks": [{"uri": uri, "flavor": "presenter/delivery", "mimetype": "video/mp4"}]})
            self.db.set_access(user_key(ctx.email), oc, True)
            ids.append(oc)
        self.db.set_map(url, ids[0] if ids else None, None if ids else "Lektion ohne abrufbares Video")
        if ids:
            self.db.set_link_video(url, ids[0])
        return ids

    def _headers(self, ctx, oc_id: str, uri: str) -> dict:
        if not vd.is_h5p(oc_id):
            return self._token(ctx, oc_id)
        from .h5p import H5PError
        try:
            return self.web.file_headers(ctx, uri)
        except H5PError as ex:
            raise OpencastError(str(ex))

    def _check_h5p_file(self, ctx, oc_id: str, path: Path) -> None:
        """Ohne gueltige Sitzung liefert Moodle statt des Videos die Anmeldeseite; sonst Dauer nachtragen."""
        from .video_worker import media_seconds
        secs = media_seconds(path)
        if not secs:
            self.web.forget(ctx)
            raise OpencastError("Moodle hat statt des Videos etwas anderes geliefert (Sitzung abgelaufen?).")
        self.db.x("UPDATE videos SET duration_ms=? WHERE oc_id=?", (int(secs * 1000), oc_id))

    def _inbox_bytes(self) -> int:
        return sum(f.stat().st_size for f in self.inbox.glob("*") if f.is_file())

    def fetch_pending(self, ctx) -> int:
        """Alle wartenden Videos, die die Person sehen darf, in den Eingang laden. -> Anzahl"""
        from .video_worker import download
        self.inbox.mkdir(parents=True, exist_ok=True)
        n, seen = 0, set()
        while True:
            r = next((x for x in self.pending(ctx) if x["oc_id"] not in seen), None)
            if r is None:
                return n
            oc = r["oc_id"]
            seen.add(oc)
            if self._inbox_bytes() > self.max_bytes or shutil.disk_usage(self.inbox).free < MIN_FREE_BYTES:
                log.info("Video-Eingang voll - Rest wird beim naechsten Aufruf geladen")
                return n
            files: list[Path] = []
            try:
                for i, uri in enumerate(vd.pick_fetch_tracks(json.loads(r["tracks"] or "[]"), self.slides)):
                    if not (urllib.parse.urlsplit(uri).hostname or "").endswith(".lmu.de"):
                        continue
                    part, dest = self.inbox / f"{oc}.{i}.teil", self.inbox / f"{oc}.{i}.mp4"
                    part.unlink(missing_ok=True)
                    download(uri, part, headers=lambda: self._headers(ctx, oc, uri))
                    if vd.is_h5p(oc):
                        self._check_h5p_file(ctx, oc, part)
                    part.replace(dest)
                    files.append(dest)
                if not files:
                    raise OpencastError("Keine herunterladbare Videodatei.")
                self.db.set_local(oc, [str(f) for f in files])
                n += 1
                log.info("%s geladen (%.0f MB)", oc, sum(f.stat().st_size for f in files) / 1e6)
            except vd.VideoError as ex:
                for f in [*files, *self.inbox.glob(f"{oc}.*.teil")]:
                    f.unlink(missing_ok=True)
                final = "nicht abrufbar" in str(ex) or "Keine herunterladbare" in str(ex)
                if r["status"] == "done":                 # nur die Folien fehlten noch
                    st = self.db.fail_slides(oc, str(ex), final=final)
                else:
                    st = self.db.fail(oc, str(ex), retry=not final)
                log.warning("%s: %s -> %s", oc, ex, st)
                if "Anmeldung" in str(ex):
                    return n
