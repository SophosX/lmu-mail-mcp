"""JSON-API fuer die Web-Oberflaeche studi.alexanderfesl.com (Pfad /api/web/*).

Login mit LMU-Mail + Passwort (gleiche Pruefung wie /connect) -> eigener Zugang (Grant kind "web") + Sitzungs-Token
(kind "websession") im HttpOnly-Cookie. Das Token wickelt wie bei Bots den Datenschluessel ein: das LMU-Passwort ist nur
waehrend einer Anfrage entschluesselbar. Schreibende Anfragen brauchen den Header X-Studi: 1 (CSRF-Schutz, zusaetzlich
SameSite=Strict).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
from typing import Any

import anyio
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse

from . import crypto, userkeys
from . import kalender as kal
from . import mwn
from .config import SCOPE_READ
from .zugang import GrantCtx

log = logging.getLogger("lmu_mail_mcp.webapi")
COOKIE = "studi_session"
SESSION_DAYS = 30
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


class ApiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def _day_start() -> float:
    now = dt.datetime.now(kal.TZ)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _disposition(name: str) -> str:
    import urllib.parse
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:150] or "datei"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name[:200])}"


def _sse(event: str, data) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _fmt_ts(ts: float | None) -> str | None:
    return dt.datetime.fromtimestamp(ts, kal.TZ).strftime("%Y-%m-%d %H:%M") if ts else None


class WebApi:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store

    # ------------------------------------------------------------------ Hilfen
    def _json(self, obj: Any, status: int = 200) -> JSONResponse:
        return JSONResponse(obj, status_code=status, headers=NO_STORE)

    def _session(self, request: Request):
        tok = request.cookies.get(COOKIE)
        if not tok:
            raise ApiError(401, "Nicht angemeldet.")
        row = self.store.lookup_token(tok, ("websession",))
        if not row:
            raise ApiError(401, "Sitzung abgelaufen. Bitte neu anmelden.")
        g = self.store.get_grant(row["grant_id"])
        if not g or self.store.is_blocked(g.email):
            raise ApiError(401, "Zugang nicht mehr gueltig.")
        try:
            data_key, password = self.store.unlock_password(tok, "websession", g.id)
        except Exception:
            raise ApiError(401, "Sitzung ungueltig. Bitte neu anmelden.")
        self.store.touch_grant(g.id)
        ctx = GrantCtx(grant_id=g.id, email=g.email, label=g.label, data_key=data_key,
                       login=g.email if g.profile == "student" else g.smtp_user, password=password)
        return g, ctx

    @staticmethod
    def _csrf(request: Request) -> None:
        if request.headers.get("x-studi") != "1":
            raise ApiError(403, "Ungueltige Anfrage.")

    def _wrap(self, fn):
        async def handler(request: Request) -> Response:
            try:
                if request.method != "GET":
                    self._csrf(request)
                return await fn(request)
            except ApiError as ex:
                return self._json({"error": ex.msg}, ex.status)
            except Exception:
                log.exception("Web-API-Fehler %s", request.url.path)
                return self._json({"error": "Interner Fehler."}, 500)
        return handler

    def routes(self) -> list[tuple[str, list[str], Any]]:
        return [
            ("/api/web/login", ["POST"], self._wrap(self.login)),
            ("/api/web/logout", ["POST"], self._wrap(self.logout)),
            ("/api/web/me", ["GET"], self._wrap(self.me)),
            ("/api/web/search", ["GET"], self._wrap(self.search)),
            ("/api/web/doc", ["GET"], self._wrap(self.doc)),
            ("/api/web/mail", ["GET"], self._wrap(self.mail)),
            ("/api/web/mail/attachment", ["GET"], self._wrap(self.mail_attachment)),
            ("/api/web/file", ["GET"], self._wrap(self.file)),
            ("/api/web/files.zip", ["GET"], self._wrap(self.files_zip)),
            ("/api/web/learn", ["GET"], self._wrap(self.learn)),
            ("/api/web/answer", ["GET", "POST"], self._wrap(self.answer)),
            ("/api/web/ai/consent", ["POST"], self._wrap(self.ai_consent)),
            ("/api/web/ai/settings", ["POST"], self._wrap(self.ai_consent)),
            ("/api/web/sync", ["GET"], self._wrap(self.sync)),
            ("/api/web/sync/refresh", ["POST"], self._wrap(self.refresh)),
            ("/api/web/telegram/link", ["POST"], self._wrap(self.telegram_link)),
        ]

    # ------------------------------------------------------------------ Anmeldung
    async def login(self, request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            raise ApiError(400, "Ungueltige Anfrage.")
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        acct, err = await self.app.web.check_login(request, email, "", password)
        if err or not acct:
            raise ApiError(429 if (err or "").startswith("Zu viele") else 401, err or "Anmeldung fehlgeschlagen.")
        grant_id, data_key = self.store.create_grant(
            email=acct["email"], profile=acct["profile"], imap_user=acct["imap_user"], smtp_user=acct["smtp_user"],
            sender_name=acct["sender_name"], password=acct["password"], kind="web", client_id=None,
            label="Web (studi)", scopes=[SCOPE_READ])
        token = crypto.new_token("ws_")
        expires = time.time() + SESSION_DAYS * 86400
        self.store.add_token(token, grant_id, "websession", data_key, expires, {"scopes": [SCOPE_READ]})
        self.store.audit(email=acct["email"], grant_id=grant_id, client="Web (studi)", action="web_login")
        resp = self._json({"ok": True, "email": acct["email"]})
        resp.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, secure=True, samesite="strict",
                        path="/")
        return resp

    async def logout(self, request: Request) -> Response:
        tok = request.cookies.get(COOKIE)
        if tok:
            row = self.store.lookup_token(tok, ("websession",))
            if row:
                self.store.delete_grant(row["grant_id"])
        resp = self._json({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    async def me(self, request: Request) -> Response:
        g, ctx = self._session(request)
        name = (g.sender_name or g.email.split("@")[0].split(".")[-1]).strip()
        return self._json({"email": g.email, "name": name, "oc_access": bool(self.store.get_flag(g.email, "oc_ok")),
                           "ai": self._ai_status(g.email), "sources": self._sources_status(g.email)})

    def _sources_status(self, email: str) -> dict:
        """Welche persoenlichen Quellen sind verbunden? (fuer Hinweise in Suche, KI und Quellen-Seite)"""
        email = email.lower()
        tg = self.store.tg_account(email)
        tg_ok = bool(self.cfg.enable_telegram and self.app.tg.available() and tg and tg["enc_session"]
                     and self.store.tg_chats(email))
        with self.app.wissen._lock:
            own_af = self.app.wissen.db.execute("SELECT 1 FROM docs WHERE scope=? LIMIT 1",
                                                (f"altfragen:{email}",)).fetchone()
        af_ok = bool(own_af) or any(x.startswith("altfragen:") for x in self.app.wissen.shared_scopes(email))
        return {"telegram": tg_ok, "telegram_linked": bool(tg and tg["enc_session"]), "altfragen": af_ok,
                "oc": bool(self.store.get_flag(email, "oc_ok")), "lsf": bool(self.store.get_flag(email, "lsf_ok"))}

    def _ai_status(self, email: str) -> dict:
        used = self.store.ai_usage_since(email, _day_start())
        enabled = not self.store.get_flag(email, "ai_off")
        return {"available": self.app.ki.available(), "enabled": enabled, "consent": enabled,
                "personal": not self.store.get_flag(email, "ai_no_personal"),
                "used_today": used["answers"], "limit": self.cfg.ai_daily_limit}

    # ------------------------------------------------------------------ Suche
    async def search(self, request: Request) -> Response:
        g, ctx = self._session(request)
        q = (request.query_params.get("q") or "").strip()
        if len(q) < 2:
            raise ApiError(400, "Bitte mindestens 2 Zeichen eingeben.")
        srcs = {s for s in (request.query_params.get("sources") or "wissen,telegram").split(",")
                if s in ("wissen", "telegram", "mail")}
        limit = max(1, min(int(request.query_params.get("limit") or 10), 25))
        out = await self.app.bundle_search(g, ctx, "Web (studi)", q, srcs, limit, best_passage=True)
        # Begriffe zum Markieren = was die Suche tatsaechlich verwendet (Stamm, Synonyme)
        from .wissen import query_groups
        out["terms"] = sorted({re.sub(r'["*]', "", a).strip() for grp in query_groups(q) for a in grp} - {""},
                              key=len, reverse=True)[:24]
        from .ranking import nice_title
        for h in out.get("wissen", []):
            h["display_title"] = nice_title(h["title"], h.get("type", ""))
            sc, url = h.get("scope", ""), h["url"]
            # Moodle-Dateien im Browser: ohne /webservice (das braucht ein Token) -> normale Moodle-Anmeldung
            h["open_url"] = url.replace("/webservice/pluginfile.php", "/pluginfile.php") if sc.startswith("moodle:") \
                else url
            h["downloadable"] = h.get("type") == "pdf" or "pluginfile.php" in url or "drive.google.com/file/" in url \
                or "docs.google.com/" in url or re.search(
                r"\.(pdf|docx?|pptx?|xlsx?|zip)(\?|$)", url, re.I) is not None
        if any(h.get("scope", "").startswith("moodle:") for h in out.get("wissen", [])):
            try:   # "aus deinem Kurs" vs. "geteilt (offener Kurs)"
                own = {f"moodle:{c['course_id']}" for c in
                       await anyio.to_thread.run_sync(lambda: self.app._user_courses(ctx))}
            except Exception:  # noqa: BLE001
                own = set()
            for h in out["wissen"]:
                if h.get("scope", "").startswith("moodle:"):
                    h["shared"] = h["scope"] not in own
        return self._json(out)

    async def doc(self, request: Request) -> Response:
        g, ctx = self._session(request)
        url = request.query_params.get("url") or ""
        try:
            res = await anyio.to_thread.run_sync(
                lambda: self.app.doc_live(ctx, url, request.query_params.get("search"), 120000))
        except LookupError as ex:
            raise ApiError(404, str(ex))
        except PermissionError as ex:
            raise ApiError(403, str(ex))
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="web_doc", detail={"url": url[:100]})
        return self._json(res)

    async def mail(self, request: Request) -> Response:
        g, ctx = self._session(request)
        folder = request.query_params.get("folder") or "INBOX"
        try:
            uid = int(request.query_params.get("uid") or "")
        except ValueError:
            raise ApiError(400, "Ungueltige Mail-Nummer.")
        acct = self.app._acct_for(g, ctx)
        from . import mailbox as mb
        try:
            msg = await anyio.to_thread.run_sync(lambda: self.app._imap(
                acct, lambda c: mb.read_message(c, folder, uid, False, 60000, False)))
        except Exception as ex:  # noqa: BLE001
            raise ApiError(404, f"Mail nicht lesbar ({str(ex)[:80]}).")
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="web_mail",
                         detail={"folder": folder, "uid": uid})
        return self._json(msg)

    async def mail_attachment(self, request: Request) -> Response:
        g, ctx = self._session(request)
        folder = request.query_params.get("folder") or "INBOX"
        try:
            uid, idx = int(request.query_params.get("uid") or ""), int(request.query_params.get("index") or "")
        except ValueError:
            raise ApiError(400, "Ungueltige Anfrage.")
        from . import mailbox as mb
        acct = self.app._acct_for(g, ctx)
        try:
            name, ctype, data = await anyio.to_thread.run_sync(lambda: self.app._imap(
                acct, lambda c: mb.attachment_raw(c, folder, uid, idx)))
        except Exception as ex:  # noqa: BLE001
            raise ApiError(404, f"Anhang nicht verfuegbar ({str(ex)[:80]}).")
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="web_mail_attachment",
                         detail={"folder": folder, "uid": uid, "index": idx})
        return Response(data, media_type=ctype or "application/octet-stream",
                        headers={"Content-Disposition": _disposition(name), "Cache-Control": "private, no-store",
                                 "X-Content-Type-Options": "nosniff"})

    async def file(self, request: Request) -> Response:
        g, ctx = self._session(request)
        url = request.query_params.get("url") or ""
        try:
            res = await anyio.to_thread.run_sync(lambda: self.app.file_for(ctx, url))
        except LookupError as ex:
            raise ApiError(404, str(ex))
        except PermissionError as ex:
            raise ApiError(403, str(ex))
        except Exception as ex:  # noqa: BLE001
            log.warning("Download %s: %s", url[:80], type(ex).__name__)
            raise ApiError(502, "Die Datei konnte gerade nicht geladen werden. Bitte spaeter erneut versuchen.")
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="web_file", detail={"url": url[:100]})
        if isinstance(res, str):
            return RedirectResponse(res, status_code=302)
        name, ctype, data = res
        return Response(data, media_type=ctype or "application/octet-stream",
                        headers={"Content-Disposition": _disposition(name), "Cache-Control": "private, no-store",
                                 "X-Content-Type-Options": "nosniff"})

    @staticmethod
    def _parse_actions(raw: str, sources: list[dict]) -> dict | None:
        """KI-Vorschlaege pruefen: nur erlaubte Typen, nur existierende Quellen, kurze Texte."""
        m = re.search(r"\{.*\}", raw or "", re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return None
        by_n = {s["n"] if "n" in s else i: s for i, s in enumerate(sources, 1)}
        allowed = {"ansehen", "herunterladen", "lernen", "quiz", "zusammenfassen", "altfragen", "oeffnen", "quellen"}
        acts = []
        for a in (data.get("aktionen") or [])[:5]:
            if not isinstance(a, dict) or a.get("typ") not in allowed:
                continue
            label = str(a.get("label") or "")[:40].strip()
            if a["typ"] == "quellen":
                if "altfrage" not in label.lower() and "docsdocs" not in label.lower():   # nicht selbst verbindbar
                    acts.append({"type": "quellen", "label": label or "Quellen verbinden"})
                continue
            if a["typ"] == "altfragen":
                acts.append({"type": "altfragen", "label": label or "Altfragen üben",
                             "topic": str(a.get("thema") or "")[:60]})
                continue
            try:
                src = by_n.get(int(a.get("quelle")))
            except (TypeError, ValueError):
                src = None
            if not src:
                continue
            acts.append({"type": a["typ"], "label": label, "url": src["url"], "title": src["title"],
                         "external": bool(src.get("external")), "scope": src.get("scope", "")})
        follow = [str(x)[:120] for x in (data.get("folgefragen") or []) if isinstance(x, str)][:3]
        return {"actions": acts, "followups": follow} if (acts or follow) else None

    async def files_zip(self, request: Request) -> Response:
        """Mehrere Dateien aus der Wissensbasis als ZIP (Moodle/OC ueber den eigenen Zugang, oeffentliche direkt)."""
        import io
        import urllib.request
        import zipfile
        g, ctx = self._session(request)
        urls = list(dict.fromkeys(request.query_params.getlist("url")))[:25]
        if not urls:
            raise ApiError(400, "Keine Dateien ausgewaehlt.")

        def build() -> tuple[bytes, int]:
            buf, total, n = io.BytesIO(), 0, 0
            names: set[str] = set()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for u in urls:
                    try:
                        from . import wissen as wis
                        res = wis.drive_fetch(u) if wis.drive_file_id(u) else self.app.file_for(ctx, u)
                        if isinstance(res, str):     # oeffentlich: bekannte, gecrawlte Adresse direkt laden
                            req = urllib.request.Request(res, headers={"User-Agent": "studi-download/1.0"})
                            with urllib.request.urlopen(req, timeout=30) as r:
                                data = r.read(60 * 1024 * 1024)
                            name = urllib.parse.unquote(res.rsplit("/", 1)[-1].split("?")[0]) or "datei"
                        else:
                            name, _ctype, data = res
                    except Exception as ex:  # noqa: BLE001
                        log.warning("ZIP: %s uebersprungen (%s)", u[:80], type(ex).__name__)
                        continue
                    total += len(data)
                    if total > 200 * 1024 * 1024:
                        break
                    base, k = re.sub(r"[\\/:*?\"<>|]", "_", name)[:120] or "datei", 1
                    while base in names:
                        k += 1
                        base = f"{k}_{base}"
                    names.add(base)
                    z.writestr(base, data)
                    n += 1
            return buf.getvalue(), n
        data, n = await anyio.to_thread.run_sync(build)
        if not n:
            raise ApiError(502, "Keine der Dateien konnte geladen werden.")
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="web_files_zip", detail={"files": n})
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="studi-dateien.zip"',
                                 "Cache-Control": "private, no-store"})

    async def learn(self, request: Request) -> Response:
        """Lernkarten / Quiz / Zusammenfassung aus einem Dokument (KI, zwischengespeichert pro Dokument + Art)."""
        g, ctx = self._session(request)
        url = request.query_params.get("url") or ""
        mode = request.query_params.get("mode") or "karten"
        from . import ki as kim
        if mode not in kim.LEARN_TASKS:
            raise ApiError(400, "Unbekannte Lernart.")
        if not self.app.ki.available():
            raise ApiError(503, "KI ist noch nicht eingerichtet.")
        if self.store.get_flag(g.email, "ai_off"):
            raise ApiError(409, "KI-Funktionen sind ausgeschaltet (Kontomenue).")
        try:
            doc = await anyio.to_thread.run_sync(lambda: self.app.doc_live(ctx, url, None, 200000))
        except LookupError as ex:
            raise ApiError(404, str(ex))
        except PermissionError as ex:
            raise ApiError(403, str(ex))
        text = doc.get("text") or ""
        if len(text) < 200:
            raise ApiError(422, "Aus diesem Dokument laesst sich kein Lernmaterial erstellen (zu wenig Text).")
        import hashlib
        key = "learn:" + hashlib.sha256((url + "|" + mode + "|" + text[:200000]).encode()).hexdigest()
        cached = self.app.ki.cached(key)
        if cached:
            return self._json({**json.loads(cached), "url": url, "mode": mode, "cached": True})
        if self.store.ai_usage_since(g.email, _day_start())["answers"] >= self.cfg.ai_daily_limit:
            raise ApiError(429, f"Tageskontingent von {self.cfg.ai_daily_limit} KI-Aktionen erreicht.")
        from .ranking import nice_title
        try:
            data, u = await kim.learn(self.app.ki, nice_title(doc["title"], doc.get("type", "")), text, mode)
        except Exception as ex:  # noqa: BLE001
            log.warning("Lernmaterial fehlgeschlagen: %s", type(ex).__name__)
            raise ApiError(502, "Die KI konnte gerade kein Lernmaterial erstellen. Bitte nochmal versuchen.")
        self.store.add_ai_usage(g.email, kind=f"learn:{mode}", model=self.cfg.ai_model, in_tokens=u["in"],
                                out_tokens=u["out"], cache_read=0, cache_write=0, cost_usd=u["cost_usd"])
        if not data:
            raise ApiError(502, "Die KI-Antwort war unvollstaendig. Bitte nochmal versuchen.")
        self.app.ki._cache[key] = (time.time() + 86400 * 6, json.dumps(data))   # Lernmaterial 7 Tage behalten
        return self._json({**data, "url": url, "mode": mode, "cached": False})

    # ------------------------------------------------------------------ KI-Antwort
    async def ai_consent(self, request: Request) -> Response:
        g, _ctx = self._session(request)
        body = await request.json()
        if "personal" in body:      # KI darf eigene Mails/Telegram lesen (Standard: ja)
            if body["personal"]:
                self.store.delete_flag(g.email, "ai_no_personal")
            else:
                self.store.set_flag(g.email, "ai_no_personal")
            return self._json({"ok": True, "ai": self._ai_status(g.email)})
        on = bool(body.get("enabled", body.get("accept")))
        if on:
            self.store.delete_flag(g.email, "ai_off")
        else:
            self.store.set_flag(g.email, "ai_off")
        self.store.audit(email=g.email, grant_id=g.id, client="Web (studi)", action="ai_settings",
                         detail={"enabled": on})
        return self._json({"ok": True, "ai": self._ai_status(g.email)})

    async def answer(self, request: Request) -> Response:
        g, ctx = self._session(request)
        history: list[dict] = []
        deep = request.query_params.get("deep") == "1"
        if request.method == "POST":      # Nachfrage: bisheriges Gespraech mitgeben
            body = await request.json()
            q = str(body.get("q") or "").strip()[:300]
            deep = deep or bool(body.get("deep"))
            for t in (body.get("history") or [])[-3:]:
                if isinstance(t, dict) and t.get("q") and t.get("a"):
                    history.append({"q": str(t["q"])[:300], "a": str(t["a"])[:1500]})
        else:
            q = (request.query_params.get("q") or "").strip()[:300]
        if len(q) < 2:
            raise ApiError(400, "Bitte eine Frage eingeben.")
        ki = self.app.ki
        if not ki.available():
            raise ApiError(503, "KI-Antworten sind noch nicht eingerichtet.")
        if self.store.get_flag(g.email, "ai_off"):
            raise ApiError(409, "KI-Antworten sind ausgeschaltet.")
        today = dt.datetime.now(kal.TZ).date()
        # Suche fuer Nachfragen mit der Ausgangsfrage anreichern ("und wo?" allein findet nichts)
        search_q = (q + " " + history[0]["q"]) if history else q
        from .ranking import PERSONAL
        personal_q = bool(PERSONAL.search(q)) or bool(history and PERSONAL.search(history[0]["q"]))
        use_personal = personal_q and not self.store.get_flag(g.email, "ai_no_personal")
        sources, timeline = await anyio.to_thread.run_sync(
            lambda: self.app.answer_sources(ctx, search_q, max_sources=4 if use_personal else 8))
        if use_personal:   # eigene Mails/Telegram zuerst - die Frage dreht sich darum
            sources = await self.app.personal_sources(g, ctx, search_q) + sources
        from . import ki as kim
        key = ki.cache_key(q + "|" + json.dumps(history, ensure_ascii=False) + ("|deep" if deep else ""), sources, today)
        email, gid = g.email, g.id

        async def events():
            yield _sse("sources", [{"n": i, "title": s["title"], "url": s["url"], "source": s["source"],
                                    "scope": s["scope"], "outdated": s["outdated"], "mail": s.get("mail")}
                                   for i, s in enumerate(sources, 1)])
            if not sources:
                yield _sse("done", {"empty": True})
                return
            hit = ki.cached(key)
            if hit:
                yield _sse("delta", {"text": hit})
                acts = json.loads(ki.cached(key + ":a") or "{}")
                if acts:
                    yield _sse("actions", acts)
                self.store.add_ai_usage(email, kind="answer", model=self.cfg.ai_model, in_tokens=0, out_tokens=0,
                                        cache_read=0, cache_write=0, cost_usd=0.0, cached=True)
                yield _sse("done", {"cached": True})
                return
            if self.store.ai_usage_since(email, _day_start())["answers"] >= self.cfg.ai_daily_limit:
                yield _sse("fail", {"error": f"Tageskontingent von {self.cfg.ai_daily_limit} KI-Antworten erreicht "
                                              f"- die normale Suche funktioniert weiter."})
                return
            st = self._sources_status(email)
            status = ("Status der Quellen dieser Person: Telegram " + ("verbunden" if st["telegram"] else
                      ("verbunden, aber keine Gruppe freigegeben" if st["telegram_linked"] else "NICHT verbunden"))
                      + "; Altfragen (docsdocs) " + ("verfügbar" if st["altfragen"] else "NICHT angebunden")
                      + "; OC " + ("verbunden" if st["oc"] else "noch nicht geprüft")
                      + "; LSF " + ("verbunden" if st["lsf"] else "noch nicht geprüft") + ".")
            prompt = kim.build_prompt(q, sources, timeline, today, history, status)
            text = []
            web_sources: list[dict] = []
            tail = {"buf": "", "hold": False, "actions": ""}

            def visible(chunk: str) -> str:
                """Text bis zur Aktionen-Zeile durchlassen; ab '<<<' zurueckhalten (wird JSON fuer Knoepfe)."""
                if tail["hold"]:
                    tail["actions"] += chunk
                    return ""
                tail["buf"] += chunk
                i = tail["buf"].find("<<<")
                if i >= 0:
                    out, tail["actions"], tail["hold"] = tail["buf"][:i], tail["buf"][i:], True
                    tail["buf"] = ""
                    return out
                k = len(tail["buf"]) - (2 if tail["buf"].endswith("<<") else 1 if tail["buf"].endswith("<") else 0)
                out, tail["buf"] = tail["buf"][:k], tail["buf"][k:]
                return out
            try:
                # mit privaten Inhalten keine Web-Suche (eine praeparierte Mail koennte sonst Daten hinausschleusen)
                from .ranking import PERSONAL_DATA
                web_ok = (self.cfg.ai_web_search and not any(s["scope"] in ("mail", "telegram") for s in sources)
                          and not personal_q and not PERSONAL_DATA.search(q))
                from .ki_tools import ToolRunner
                runner = ToolRunner(self.app, g, ctx)
                # Denktiefe: persoenliche/komplexe Fragen gruendlicher, einfache schnell; "Gruendlicher suchen" = hoch
                effort = "high" if deep else ("medium" if (personal_q or PERSONAL_DATA.search(q) or len(q) > 70)
                                              else self.cfg.ai_effort)
                async for ev in ki.stream(prompt, first_web_n=len(sources) + 1, web=web_ok, runner=runner,
                                          effort=effort, deep=deep):
                    if ev["type"] == "delta":
                        vis = visible(ev["text"])
                        if vis:
                            text.append(vis)
                            yield _sse("delta", {"text": vis})
                    elif ev["type"] == "searching":
                        yield _sse("searching", {})
                    elif ev["type"] == "tool":
                        yield _sse("tool", {"name": ev["name"], "label": ev["label"]})
                    elif ev["type"] == "tool_done":
                        yield _sse("tool_done", {"name": ev["name"], "summary": ev["summary"]})
                    elif ev["type"] == "web_source":
                        from .ranking import nice_title
                        row = self.app.wissen.get(ev["url"])      # schon in unserer Wissensbasis? -> eigene Ansicht
                        src = {"n": ev["n"], "url": ev["url"], "scope": "web", "outdated": None,
                               "source": "Wissensbasis" if row else "Web-Suche",
                               "title": nice_title(row["title"], row["kind"]) if row else nice_title(ev["title"]),
                               "external": not (row and row["scope"] == "public")}
                        web_sources.append(src)
                        yield _sse("source", src)
                    else:
                        u = ev["usage"]
                        self.store.add_ai_usage(email, kind="answer", model=self.cfg.ai_model, in_tokens=u["in"],
                                                out_tokens=u["out"], cache_read=u["cache_read"],
                                                cache_write=u["cache_write"], cost_usd=ev["cost_usd"])
                        if ev["stop_reason"] == "refusal":
                            yield _sse("fail", {"error": "Darauf kann die KI hier nicht antworten."})
                            return
                        if tail["buf"] and not tail["hold"]:
                            text.append(tail["buf"])
                            yield _sse("delta", {"text": tail["buf"]})
                        acts = self._parse_actions(tail["actions"], sources + web_sources)
                        if acts and not any(x.startswith("altfragen:") for x in
                                            self.app._wissen_scopes(ctx, [], kick=False)):
                            acts["actions"] = [a for a in acts["actions"] if a["type"] != "altfragen"]
                        if acts:
                            yield _sse("actions", acts)
                        full = "".join(text).strip()
                        # nicht zwischenspeichern: mit Web-/Dokument-Belegen (Nummern) oder persoenlichen Daten
                        if full and not web_sources and not runner.used:
                            ki.remember(key, full)
                            ki.remember(key + ":a", json.dumps(acts or {}))
                            # Lernsignal (anonym): welche der gezeigten Quellen hat die KI wirklich zitiert?
                            nums = {int(n) for n in re.findall(r"\[(\d+)\]", full)}
                            cited = [s["url"] for i, s in enumerate(sources, 1) if i in nums]
                            try:
                                from .ranking import term_key
                                know = [s["url"] for s in sources if s["scope"] not in ("mail", "telegram")]
                                self.app.wissen.record_signals(term_key(q), know, [u for u in cited if u in know])
                            except Exception:  # noqa: BLE001
                                log.warning("Lernsignal nicht gespeichert")
                        yield _sse("done", {"cached": False})
            except Exception as ex:  # noqa: BLE001
                log.warning("KI-Antwort fehlgeschlagen: %s %s", type(ex).__name__, str(ex)[:300])
                yield _sse("fail", {"error": "Die KI-Antwort ist gerade nicht verfuegbar. Die Treffer unten gelten "
                                              "trotzdem."})
            self.store.audit(email=email, grant_id=gid, client="Web (studi)", action="ai_answer",
                             detail={"query_len": len(q), "sources": len(sources)})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ------------------------------------------------------------------ Sync-Uebersicht
    def _sync_status(self, g, ctx: GrantCtx) -> dict:
        app, store, w = self.app, self.store, self.app.wissen
        runs = w.runs()
        stats = {(st["source"], st["scope"]): st for st in w.stats()}
        # Web (oeffentlich)
        pub = [st for (src, sc), st in stats.items() if sc == "public"]
        web_last = max((runs.get(st["source"], {}).get("finished") or 0 for st in pub), default=0)
        out = {"web": {"state": "ok" if pub else "leer", "documents": sum(st["docs"] for st in pub),
                       "sources": len(pub), "last_update": _fmt_ts(web_last)}}
        # OC
        oc_ok = store.get_flag(g.email, "oc_ok")
        oc_run = runs.get("oc-intern", {})
        vpn_raw = userkeys.get(store, ctx, "vpn")
        vpn_exp = mwn.VpnConfig.from_json(vpn_raw).expires if vpn_raw else None
        cal_rows = [store.get_calendar(x.id) for x in store.list_grants(g.email)]
        cal = max((r for r in cal_rows if r and r["last_fetch"]), key=lambda r: r["last_fetch"], default=None)
        out["oc"] = {"state": "ok" if oc_ok else ("unbekannt" if not store.get_flag(g.email, "oc_checked") else "kein Zugang"),
                     "info_pages": stats.get(("oc-intern", "oc"), {}).get("docs", 0) if oc_ok else 0,
                     "last_update": _fmt_ts(oc_run.get("finished")),
                     "calendar_events": cal["events"] if cal else None,
                     "calendar_last_fetch": _fmt_ts(cal["last_fetch"]) if cal else None,
                     "vpn_valid_until": _fmt_ts(vpn_exp)[:10] if vpn_exp else None}
        # Moodle
        out["moodle"] = self._moodle_status(ctx, runs) if self.cfg.enable_moodle else \
            {"state": "aus", "detail": "Moodle ist auf diesem Server deaktiviert."}
        # Telegram
        tg = {"state": "nicht verbunden"}
        if self.cfg.enable_telegram and app.tg.available():
            key = app.tg.key_for(g.email, ctx.password, False)
            acc = app.tg.account(g.email, key) if key else None
            if acc:
                tg = {"state": "ok", "account": acc["name"],
                      "groups": [c["title"] for c in store.tg_chats(g.email)]}
        out["telegram"] = tg
        # Altfragen
        scopes = app._wissen_scopes(ctx, [], kick=False)
        subs = w.altfragen_subjects(scopes)
        out["altfragen"] = {"state": "ok" if subs else "keine", "questions": sum(x["questions"] for x in subs),
                            "subjects": len(subs)}
        out["mail"] = {"state": "ok", "address": g.email}
        # LSF (offizieller Notenspiegel, ueber das eduVPN) - Status aus der letzten erfolgreichen Anmeldung
        lsf_ts = store.get_flag(g.email, "lsf_ok")
        progs = store.get_flag(g.email, "lsf_programs")
        out["lsf"] = {"state": "ok" if lsf_ts else "unbekannt", "last_check": _fmt_ts(lsf_ts),
                      "programs": json.loads(userkeys.get(store, ctx, "lsf_programs") or "[]") if progs else []}
        # Studi-Drive (Zusammenfassungen) - geteilte Quelle
        drive = stats.get(("studi-drive", "public"), {})
        out["drive"] = {"state": "ok" if drive.get("docs") else "leer", "files": drive.get("docs", 0),
                        "last_update": _fmt_ts(runs.get("studi-drive", {}).get("finished"))}
        return out

    def _moodle_status(self, ctx: GrantCtx, runs: dict) -> dict:
        app = self.app
        try:
            courses = app._user_courses(ctx)
        except Exception as ex:  # noqa: BLE001
            return {"state": "fehler", "detail": str(ex)[:120]}
        own = {f"moodle:{c['course_id']}" for c in courses}
        indexed = [c for c in courses if runs.get(f"moodle:{c['course_id']}", {}).get("finished")]
        shared = [x for x in app._wissen_scopes(ctx, [], kick=False) if x.startswith("moodle:") and x not in own]
        last = max((runs.get(f"moodle:{c['course_id']}", {}).get("finished") or 0 for c in courses), default=0)
        return {"state": "ok", "courses": len(courses), "indexed": len(indexed),
                "shared_open_courses": len(shared), "last_update": _fmt_ts(last)}

    async def sync(self, request: Request) -> Response:
        g, ctx = self._session(request)
        return self._json(await anyio.to_thread.run_sync(lambda: self._sync_status(g, ctx)))

    async def refresh(self, request: Request) -> Response:
        g, ctx = self._session(request)
        body = await request.json()
        what = str(body.get("source", ""))
        notes: list[str] = []
        if what in ("moodle", "oc", "all"):
            await anyio.to_thread.run_sync(lambda: self.app._wissen_scopes(ctx, notes, kick=True))
        if what in ("lsf", "all"):
            try:
                res = await anyio.to_thread.run_sync(lambda: self.app.lsf.check(ctx))
                if res["logged_in"]:
                    userkeys.put(self.store, ctx, "lsf_programs", json.dumps(res["programs"], ensure_ascii=False))
                    self.store.set_flag(g.email, "lsf_programs")
                    notes.append(f"LSF verbunden: {', '.join(res['programs']) or 'Notenspiegel erreichbar'}.")
                else:
                    notes.append("LSF: Anmeldung nicht bestaetigt.")
            except mwn.MwnError as ex:
                notes.append(f"LSF: {ex}")
        if what in ("calendar", "all") and self.cfg.enable_calendar:
            try:
                await anyio.to_thread.run_sync(lambda: self.app.calendar.events(ctx, refresh=True))
                notes.append("Stundenplan aktualisiert.")
            except mwn.MwnError as ex:
                notes.append(f"Stundenplan: {ex}")
        return self._json({"ok": True, "notes": notes or ["Alles ist aktuell."]})

    async def telegram_link(self, request: Request) -> Response:
        g, ctx = self._session(request)
        if not (self.cfg.enable_telegram and self.app.tg.available()):
            raise ApiError(503, "Telegram ist auf diesem Server nicht eingerichtet.")
        key = await anyio.to_thread.run_sync(lambda: self.app.tg.key_for(g.email, ctx.password, True))
        return self._json({"url": self.app.tg.create_link(g.email, key), "valid_minutes": 30})
