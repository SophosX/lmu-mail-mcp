"""Interaktive Moodle-Lektionen (H5P, mod_hvp) als Text und Bilder.

Die Moodle-App-Schnittstelle liefert fuer mod_hvp nur den Titel. Der Inhalt steht als JSON in der Aktivitaetsseite;
dafuer meldet sich die Bruecke mit dem LMU-Login der Person im Web-Moodle an (Sitzung nur im Arbeitsspeicher).

Moodle wertet das Oeffnen der Seite als "angesehen" - deshalb wird eine Lektion nur geladen, wenn sie jemand
ausdruecklich aufruft (lmu_wissen_seite), nie beim Indexieren im Hintergrund.
"""

from __future__ import annotations

import html
import io
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from . import mwn

log = logging.getLogger("lmu_mail_mcp.h5p")

STAMP = "h5p:"                      # lastmod-Praefix der geladenen Lektionen
MAX_AGE_S = 7 * 86400
SESSION_TTL_S = 30 * 60
MAX_IMAGES = 150
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_WIDTH = 1800

# Felder mit Lerninhalt; alles andere (Knopf-Beschriftungen, Verhalten, Rechte) wird uebergangen
_TEXT_KEYS = {"text", "question", "questions", "title", "label", "description", "content", "header", "textField",
              "textHolder", "taskDescription", "introduction", "intro", "answer", "tip", "tips", "alt", "hover",
              "contentName", "summary", "statements", "statement", "definition", "main", "subs", "subtitle", "heading",
              "caption", "body", "bodyText", "chosenFeedback", "feedback", "correctFeedback", "date", "solution",
              "solutionText", "introductionText", "word", "clue", "imageAltText", "tipLabel"}
_SKIP_KEYS = {"l10n", "ui", "UI", "behaviour", "copyright", "metadata", "library", "subContentId", "override",
              "overallFeedback", "a11y", "currikiSettings", "confirmCheck", "confirmRetry", "scoreBarLabel",
              "textTracks", "resultScreen", "texts", "endGame", "bookmarks", "endscreens"}
_NO_TITLE = {"", "untitled", "unbenannt", "text", "image", "ohne titel"}


class H5PError(Exception):
    pass


def clean(s: str) -> str:
    s = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/tr|/div)\s*/?>", "\n", s)
    s = re.sub(r"(?i)<\s*li[^>]*>", "- ", s)
    s = re.sub(r"(?i)</t[dh]>", " | ", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return "\n".join(x for x in (re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in s.splitlines()) if x)


def parse_page(page: str) -> dict:
    """H5PIntegration aus der Moodle-Seite -> {"title", "library", "params", "content_url"}"""
    m = re.search(r"H5PIntegration\s*=\s*(?=\{)", page)
    if not m:
        raise H5PError("Die Seite enthaelt keine H5P-Lektion.")
    try:
        data, _ = json.JSONDecoder().raw_decode(page, m.end())
        c = next(iter((data.get("contents") or {}).values()))
        params = c["jsonContent"]
        params = json.loads(params) if isinstance(params, str) else params
    except (ValueError, StopIteration, KeyError, TypeError, AttributeError):
        raise H5PError("Der Inhalt der H5P-Lektion ist nicht lesbar.")
    meta = c.get("metadata") or {}
    return {"title": clean(str(meta.get("title") or c.get("title") or "")), "library": str(c.get("library") or ""),
            "params": params, "content_url": str(c.get("contentUrl") or "")}


def _mmss(v) -> str:
    try:
        s = int(float(v))
    except (TypeError, ValueError):
        return ""
    return f"{s // 60:02d}:{s % 60:02d}"


def extract(params, content_url: str = "") -> dict:
    """-> {"text", "images": [url], "videos": [url]} in der Reihenfolge der Lektion"""
    out: list[str] = []
    images: list[str] = []
    videos: list[str] = []

    def add(s: str) -> None:
        s = clean(s)
        if s and (not out or out[-1] != s):
            out.append(s)

    def media(d: dict) -> bool:
        path, mime = d.get("path"), str(d.get("mime") or "").lower()
        if not isinstance(path, str) or not path:
            return False
        ext = path.split("?")[0].rsplit(".", 1)[-1].lower()
        url = path if re.match(r"https?://", path) else f"{content_url}/{path.lstrip('/')}" if content_url else ""
        if not url:
            return True
        if mime.startswith("image/") or ext in ("png", "jpg", "jpeg", "gif", "webp", "bmp"):
            if url not in images:
                images.append(url)
                out.append(f"[Bild {len(images)}]")
        elif url not in videos:
            videos.append(url)
            out.append(f"[Video/Ton: {url}]")
        return True

    def walk(x, key: str = "") -> None:
        if isinstance(x, str):
            if key in _TEXT_KEYS:
                add(x)
        elif isinstance(x, list):
            if key == "slides":
                for i, y in enumerate(x, 1):
                    out.append(f"## Folie {i}")
                    walk(y)
            elif key == "summaries":                # je Gruppe ist die erste Aussage die richtige
                for y in x:
                    for i, s in enumerate((y or {}).get("summary") or [] if isinstance(y, dict) else []):
                        if isinstance(s, str) and clean(s):
                            out.append(("- [richtig] " if i == 0 else "- [falsch] ") + clean(s))
            else:
                for y in x:
                    walk(y, key)
        elif isinstance(x, dict):
            if media(x):
                return
            if isinstance(x.get("correct"), bool) and isinstance(x.get("text"), str):      # Antwort einer MC-Frage
                out.append(("- [richtig] " if x["correct"] else "- [falsch] ") + clean(x["text"]))
                tips = x.get("tipsAndFeedback") or {}
                fb = clean(str(tips.get("chosenFeedback") or "")) if isinstance(tips, dict) else ""
                if fb:
                    out.append(f"  ({fb})")
                return
            dur = x.get("duration")
            if isinstance(dur, dict) and "from" in dur:                 # Einblendung in einem interaktiven Video
                out.append(f"## Im Video bei {_mmss(dur['from'])}")
            title = clean(str((x.get("metadata") or {}).get("title") or "")) if isinstance(x.get("metadata"), dict) else ""
            if title.lower() not in _NO_TITLE and "library" in x and not re.search(r"H5P\.(AdvancedText|Text|Image)\b",
                                                                                 str(x["library"])):
                add(f"### {title}")
            for k, v in x.items():
                if k not in _SKIP_KEYS:
                    walk(v, k)
            if x.get("correct") in ("true", "false") and isinstance(x.get("question"), str):
                out.append("- Richtige Antwort: " + ("wahr" if x["correct"] == "true" else "falsch"))

    walk(params)
    return {"text": "\n".join(out), "images": images, "videos": videos}


def images_pdf(files: list[bytes | None], path: str) -> int:
    """Bilder einer Lektion als PDF (Seite N = Bild N) - so zeigt datei_bilder sie wie jede andere Datei. -> Anzahl"""
    from PIL import Image
    n = 0
    for i, data in enumerate(files):
        im = None
        if data:
            try:
                with Image.open(io.BytesIO(data)) as src:
                    src.seek(0)
                    rgba = src.convert("RGBA")
                im = Image.new("RGB", rgba.size, "white")
                im.paste(rgba, mask=rgba.getchannel("A"))
                n += 1
            except Exception:  # noqa: BLE001 - z. B. SVG oder defekt: leere Seite, damit die Zaehlung stimmt
                im = None
        im = im or Image.new("RGB", (400, 300), "white")
        if im.width > MAX_WIDTH:
            im = im.resize((MAX_WIDTH, max(1, round(im.height * MAX_WIDTH / im.width))))
        im.save(path, format="PDF", append=i > 0, resolution=110, quality=88)       # Seite fuer Seite: wenig Speicher
    return n


class MoodleWeb:
    """Web-Sitzung bei Med.Moodle mit dem LMU-Login der Person."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self._sess: dict[str, tuple[mwn.Http, float]] = {}
        self._locks: dict[str, threading.RLock] = defaultdict(threading.RLock)

    def _login(self, ctx) -> mwn.Http:
        h = mwn.Http()
        sso = (f"{self.base}/Shibboleth.sso/Login?entityID=" + urllib.parse.quote("https://lmuidp.lrz.de/idp/shibboleth",
                                                                                  safe="")
               + "&target=" + urllib.parse.quote(f"{self.base}/auth/shibboleth/index.php", safe=""))
        mwn.saml_login(h, h.get(sso), ctx.login, ctx.password,
                       lambda x: x.url.startswith(self.base) and "SAMLResponse" not in x.text)
        return h

    def forget(self, ctx) -> None:
        self._sess.pop(ctx.email.lower(), None)

    def file_headers(self, ctx, url: str) -> dict:
        """Cookie-Kopfzeile der Sitzung fuer eine Moodle-Datei (grosse Dateien laedt video_worker.download)."""
        email = ctx.email.lower()
        with self._locks[email]:
            s = self._sess.get(email)
            if not s or time.time() - s[1] > SESSION_TTL_S:
                try:
                    s = (self._login(ctx), time.time())
                except (OSError, urllib.error.URLError, mwn.MwnError) as ex:
                    raise H5PError(f"Anmeldung bei Moodle fehlgeschlagen ({str(ex)[:120] or type(ex).__name__}).")
                self._sess[email] = s
            req = urllib.request.Request(url)
            s[0].jar.add_cookie_header(req)
            c = req.get_header("Cookie")
        return {"Cookie": c} if c else {}

    def page(self, ctx, url: str) -> tuple[mwn.Http, mwn.Resp]:
        if not url.startswith(self.base + "/"):
            raise H5PError("Keine Adresse von Med.Moodle.")
        email = ctx.email.lower()
        with self._locks[email]:
            for attempt in (1, 2):
                s = self._sess.get(email)
                if attempt == 2 or not s or time.time() - s[1] > SESSION_TTL_S:
                    s = (self._login(ctx), time.time())
                    self._sess[email] = s
                r = s[0].get(url)
                if urllib.parse.urlsplit(r.url).path not in ("/login/index.php", "/enrol/index.php"):
                    return s[0], r
                if "/enrol/" in r.url:
                    raise H5PError("Fuer diese Lektion ist eine Einschreibung in den Kurs noetig.")
            raise H5PError("Moodle hat die LMU-Anmeldung im Web nicht uebernommen.")


def media_files(web: MoodleWeb, videos: list[str]) -> list[str]:
    """Video-/Tondateien, die in Moodle selbst liegen"""
    return [u for u in videos if u.startswith(web.base + "/") and
            re.search(r"\.(mp4|m4v|webm|mp3|m4a)$", urllib.parse.urlsplit(u).path, re.I)]


def fetch(web: MoodleWeb, ctx, url: str, with_images: bool = True) -> dict:
    """Lektion laden -> {"title", "library", "text", "videos", "images": [bytes|None]}"""
    try:
        h, r = web.page(ctx, url)
        if r.status != 200:
            raise H5PError(f"Moodle antwortet mit HTTP {r.status}.")
        p = parse_page(r.text)
        res = extract(p["params"], p["content_url"])
        files: list[bytes | None] = []
        for u in res["images"][:MAX_IMAGES] if with_images else []:
            data = None
            if u.startswith(web.base + "/"):            # nur Bilder aus Moodle selbst, nichts Fremdes nachladen
                try:
                    status, _u, _ct, _n, body = h.download(u, MAX_IMAGE_BYTES)
                    data = body if status == 200 else None
                except (mwn.MwnError, OSError, urllib.error.URLError):
                    data = None
            files.append(data)
        log.info("H5P %s: %s, %d Zeichen, %d Bilder (%d geladen), %d Videos", url.rsplit("=", 1)[-1], p["library"],
                 len(res["text"]), len(res["images"]), sum(1 for f in files if f), len(res["videos"]))
        return {"title": p["title"], "library": p["library"], "text": res["text"], "videos": res["videos"],
                "images": files}
    except mwn.MwnError as ex:
        raise H5PError(str(ex)[:200])
    except (OSError, urllib.error.URLError) as ex:
        raise H5PError(f"Moodle gerade nicht erreichbar ({type(ex).__name__}).")
