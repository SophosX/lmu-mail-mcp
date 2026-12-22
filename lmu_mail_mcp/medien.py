"""Folien und Bilder: Folienwechsel in Vorlesungsvideos erkennen (Standbild + Texterkennung je Folie) und Bilder aus
Moodle-Dateien (PDF, PowerPoint auch .ppt/.pps, Word, OpenDocument) zugaenglich machen (Seitenansicht, eingebettete
Bilder, Text in Abbildungen).

Videos: 1 Bild/s in 160x90 Graustufen -> Pixel, die sich staendig aendern (eingeblendete Kamera), werden ausgeblendet ->
grosse Aenderung im Rest = neue Folie; Folien, die mindestens 3 s stehen, werden in voller Aufloesung gespeichert und
mit tesseract gelesen; Aufbau-Folien (Text der vorigen Folie steckt in der naechsten) werden zusammengefasst.

Dateien: Der Moodle-Index legt geladene Dateien im Zwischenspeicher ab (``moodle-dateien/``; seit Moodle fuer alle
offen ist, auch Grundlage fuer Seitenansicht und Download ohne eigene Einschreibung). Der Hintergrund-Dienst wandelt
Office-Dateien mit LibreOffice in PDF um, zieht eingebettete Bilder heraus (Logos/Wiederholungen weg), liest Text in
Bildern und legt je Datei einen Eintrag ``<datei-url>#medien`` in die Wissensbasis (gleicher scope wie die Datei).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_PATH = "/var/lib/lmu-mail-mcp/medien.db"
CACHE_DIR = "/var/lib/lmu-mail-mcp/moodle-dateien"
IMAGES_DIR = "/var/lib/lmu-mail-mcp/datei-bilder"
SLIDES_DIR = "/var/lib/lmu-mail-mcp/video-folien"
OCR_LANGS = "deu+eng"
CONVERT_EXT = (".ppt", ".pps", ".pot", ".pptx", ".ppsx", ".potx", ".odp", ".doc", ".docx", ".odt", ".rtf")
TEXTLESS_EXT = (".ppt", ".pps", ".pot", ".ppsx", ".potx", ".odp", ".doc", ".rtf")   # Text erst nach Umwandlung
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp")   # Bilddateien: Bild selbst + Texterkennung
MEDIA_EXT = (".pdf",) + CONVERT_EXT + IMAGE_EXT
# Quelle des '#medien'-Eintrags je Bereich (Moodle: medien:<kurs>); prune laeuft je Quelle
MEDIA_SOURCE = {"public": "medien:drive", "oc": "medien:oc"}
MEDIA_SUFFIX = "#medien"
MIN_IMG_PX = 120            # kleinere Bilder (Symbole, Aufzaehlungszeichen) weglassen
MIN_IMG_AREA = 40_000
MAX_IMAGES = 400
MAX_IMG_PIXELS = 40_000_000   # groessere eingebettete Bilder nicht dekodieren (Speicher)
CRASH_ABORT = "Abbruch: Absturz/Speichergrenze waehrend der Auswertung"


class MediaError(Exception):
    pass


def _ext(name: str) -> str:
    return os.path.splitext((name or "").split("?")[0].lower())[1]


def norm_url(url: str) -> str:
    """Moodle-Datei-/Seiten-URL vergleichbar machen: ohne ?forcedownload/#..., pluginfile immer ueber webservice."""
    u = (url or "").strip().split("#", 1)[0]
    if "pluginfile.php" in u:
        u = u.split("?", 1)[0]
        u = re.sub(r"(?<!webservice)/pluginfile\.php", "/webservice/pluginfile.php", u)
    return u


# --------------------------------------------------------------------------- Texterkennung

def clean_ocr(text: str) -> str:
    out = []
    for ln in (text or "").splitlines():
        ln = re.sub(r"\s+", " ", ln).strip()
        letters = sum(c.isalpha() for c in ln)
        visible = sum(not c.isspace() for c in ln)
        if letters >= 3 and letters / max(1, visible) >= 0.55:
            out.append(ln)
    return "\n".join(out)


def _tesseract(g, langs: str, psm: int, timeout: float, min_conf: float = 55) -> str:
    """tesseract mit Wort-Sicherheit (TSV): unsichere Woerter (Bildrauschen, Fotos) fallen weg."""
    buf = io.BytesIO()
    g.save(buf, "PNG")
    try:
        r = subprocess.run(["tesseract", "stdin", "stdout", "-l", langs, "--psm", str(psm), "tsv"],
                           input=buf.getvalue(), capture_output=True, timeout=timeout,
                           env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except (subprocess.TimeoutExpired, OSError):
        return ""
    lines: dict[tuple, list[str]] = {}
    for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        try:
            conf = float(c[10])
        except ValueError:
            continue
        if conf >= min_conf:
            lines.setdefault((int(c[2]), int(c[3]), int(c[4])), []).append(c[11].strip())
    return clean_ocr("\n".join(" ".join(ws) for _, ws in sorted(lines.items())))


_REAL_WORD = re.compile(r"[^\W\d_]{4,}")


def meaningful(text: str) -> str:
    """Bildtext nur behalten, wenn mindestens zwei echte Woerter (>= 4 Buchstaben) oder ein langes (>= 7) darin
    stehen - Fotos, Filme und Schemata ohne Schrift liefern sonst Buchstabensalat ('won', 'foe')."""
    ws = _REAL_WORD.findall(text or "")
    return text if len(ws) >= 2 or any(len(w) >= 7 for w in ws) else ""


def ocr(img, langs: str = OCR_LANGS, thorough: bool = False, timeout: float = 120) -> str:
    """Bild (PIL) mit tesseract lesen (ein Thread). thorough (Folien): zusaetzlich doppelt vergroessert und
    schwarz-weiss - liest Tabellen/Text auf farbigem Grund, an denen der normale Durchgang scheitert; Zeilen beider
    Durchgaenge werden zusammengefuehrt."""
    from PIL import Image
    g = img.convert("L")
    if g.width < 1100:      # kleine Bilder vergroessern - tesseract mag >= 20 px Zeilenhoehe
        f = min(2.5, 1600 / max(1, g.width))
        g = g.resize((int(g.width * f), int(g.height * f)), Image.LANCZOS)
    first = _tesseract(g, langs, 3, timeout)
    if not thorough:
        return meaningful(first)
    up = g if g.width >= 2000 else g.resize((g.width * 2, g.height * 2), Image.LANCZOS)
    second = _tesseract(up.point(lambda p: 255 if p > 125 else 0), langs, 6, timeout)
    out, seen = [], set()
    for ln in (second + "\n" + first).splitlines():
        ws = _words(ln)
        if not ws or len(ws & seen) >= 0.8 * len(ws):
            continue
        seen |= ws
        out.append(ln)
    return meaningful("\n".join(out))


def jpeg_bytes(img, max_side: int = 1600, quality: int = 82) -> bytes:
    from PIL import Image
    im = img.convert("RGB")
    if max(im.size) > max_side:
        f = max_side / max(im.size)
        im = im.resize((int(im.width * f), int(im.height * f)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def _words(text: str) -> set[str]:
    """Woerter ohne Umlaute/Akzente (die Durchgaenge lesen 'ä' mal als 'a') - fuer Vergleiche."""
    import unicodedata
    t = unicodedata.normalize("NFKD", (text or "").lower().replace("ß", "ss"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return set(re.findall(r"[a-z0-9]{3,}", t))


# --------------------------------------------------------------------------- Folien aus Videos

def sample_frames(video: str | Path, w: int = 160, h: int = 90, fps: float = 1.0, timeout: float = 3600):
    """1 Bild pro Sekunde als Graustufen-Miniatur -> numpy (n, h, w) uint8."""
    import numpy as np
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", str(video), "-an", "-sn",
           "-vf", f"fps={fps},scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size, frames, t0 = w * h, [], time.time()
    try:
        while True:
            b = p.stdout.read(size)
            if len(b) < size:
                break
            frames.append(np.frombuffer(b, np.uint8))
            if time.time() - t0 > timeout:
                raise MediaError("Bildauswertung dauert zu lange.")
    finally:
        p.stdout.close()
        p.wait(timeout=60)
    if not frames:
        return np.zeros((0, h, w), np.uint8)
    return np.stack(frames).reshape(-1, h, w)


def _dilate(mask, r: int = 2):
    import numpy as np
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


def detect_slides(frames, fps: float = 1.0, *, thr: int = 20, dyn_freq: float = 0.08, big: float = 0.03,
                  min_stable_s: float = 3.0, same: float = 0.02) -> tuple[list[dict], Any, str]:
    """-> (Folien [{start, end, rep, times}], Maske der bewegten Bereiche, Hinweis)
    rep = Index des Bildes, das die Folie zeigt (das letzte ruhige vor dem Wechsel = vollstaendiger Aufbau)."""
    import numpy as np
    n = len(frames)
    if n < 4:
        return [], np.zeros(frames.shape[1:], bool), "Video zu kurz"
    d = np.empty((n - 1,) + frames.shape[1:], bool)      # (n-1, h, w) - stueckweise, spart Speicher bei 4-h-Videos
    for i in range(0, n - 1, 512):
        j = min(n - 1, i + 512)
        d[i:j] = np.abs(frames[i + 1:j + 1].astype(np.int16) - frames[i:j].astype(np.int16)) > thr
    # Kamera-Einblendung, eingebettete Filme, Dauerbewegung: Pixel, die sich oft aendern (mind. 8-mal und in >= 8 %
    # der Sekunden) - Folienwechsel aendern ein Pixel nur selten
    dyn = _dilate(d.sum(axis=0) >= max(8, dyn_freq * (n - 1)))
    if dyn.mean() > 0.6:
        return [], dyn, "ueberwiegend bewegtes Bild (keine Folienaufnahme)"
    keep = ~dyn
    denom = max(1, int(keep.sum()))
    score = (d & keep).reshape(n - 1, -1).sum(1) / denom
    cuts = [0] + [i + 1 for i, sc in enumerate(score) if sc > big] + [n]
    segs = []
    for a, b in zip(cuts, cuts[1:]):
        if (b - a) / fps >= min_stable_s:
            rep = max(a, b - 2) if b - a >= 3 else a
            thumb = frames[rep]
            if float(thumb[keep].std()) < 4:              # einfarbig (Schwarzbild, Pause)
                continue
            segs.append({"start": a / fps, "end": b / fps, "rep": rep})
    # gleiche Folie spaeter noch einmal (zurueckgeblaettert) -> eine Folie mit mehreren Zeiten
    out: list[dict] = []
    for s in segs:
        hit = None
        for o in out:
            diff = (np.abs(frames[s["rep"]].astype(np.int16) - frames[o["rep"]].astype(np.int16)) > thr) & keep
            if diff.sum() / denom < same:
                hit = o
                break
        if hit is not None and hit is not out[-1]:
            hit["times"].append([s["start"], s["end"]])
        elif hit is not None:                              # direkt danach: nur verlaengern
            hit["times"][-1][1] = s["end"]
            hit["end"] = s["end"]
        else:
            out.append({**s, "times": [[s["start"], s["end"]]]})
    return out, dyn, ""


def grab_frame(video: str | Path, t: float):
    from PIL import Image
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video),
                        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=120)
    if r.returncode != 0 or not r.stdout:
        raise MediaError("Standbild nicht lesbar")
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def extract_slides(video: str | Path, out_dir: str | Path, fps: float = 1.0, stop=None) -> dict:
    """Folien eines Videos -> JPEGs in out_dir + Liste [{n, start, end, times, text, img, w, h}]"""
    from PIL import Image
    t0 = time.time()
    frames = sample_frames(video, fps=fps)
    segs, dyn, note = detect_slides(frames, fps)
    out = Path(out_dir)
    tmp = out.with_name(out.name + ".neu")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    items = []
    for s in segs:
        if stop is not None and stop.is_set():
            shutil.rmtree(tmp, ignore_errors=True)
            raise InterruptedError()
        img = grab_frame(video, s["rep"] / fps + 0.3)
        o = img
        if dyn.any():   # bewegte Bereiche (Kamera) fuer die Texterkennung weiss uebermalen
            m = Image.fromarray((dyn * 255).astype("uint8")).resize(img.size, Image.NEAREST)
            o = img.copy()
            o.paste((255, 255, 255), mask=m)
        items.append({"start": round(s["start"], 1), "end": round(s["end"], 1),
                      "times": [[round(a, 1), round(b, 1)] for a, b in s["times"]], "text": ocr(o, thorough=True),
                      "_img": (jpeg_bytes(img, max_side=1920, quality=82), img.width, img.height)})
        del img, o
    # Aufbau-Folien: steckt der Text einer Folie fast ganz in der direkt folgenden, nur die vollstaendige behalten
    merged: list[dict] = []
    for it in items:
        if merged:
            prev = merged[-1]
            pw, cw = _words(prev["text"]), _words(it["text"])
            adjacent = abs(prev["times"][-1][1] - it["start"]) <= 2.0
            # Aufbau/Hervorhebung: Text der vorigen Folie steckt (bis auf Erkennungsrauschen) in der naechsten
            if adjacent and pw and len(pw & cw) >= 0.85 * len(pw) and len(cw) >= 0.9 * len(pw):
                it["start"] = prev["start"]
                it["times"] = prev["times"][:-1] + [[prev["times"][-1][0], it["times"][0][1]]] + it["times"][1:]
                merged[-1] = it
                continue
        merged.append(it)
    # nahezu leere Videos (z. B. nur ein Raumbild) nicht als Folien ausgeben
    if len(merged) <= 2 and not any(len(x["text"]) > 20 for x in merged):
        merged, note = [], note or "keine Folien erkannt"
    for i, it in enumerate(merged, 1):
        jpg, w, h = it.pop("_img")
        name = f"f{i:03d}.jpg"
        (tmp / name).write_bytes(jpg)
        it.update({"n": i, "img": name, "w": w, "h": h})
    for it in items:
        it.pop("_img", None)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return {"slides": merged, "note": note, "frames": int(len(frames)), "wall_s": round(time.time() - t0, 1)}


def slide_at(slides: list[dict], seconds: float) -> dict | None:
    best = None
    for s in slides:
        for a, b in s.get("times") or [[s["start"], s["end"]]]:
            if a - 1 <= seconds < b + 1:
                return s
        if s["start"] <= seconds:
            best = s
    return best


def slides_text_for(slides: list[dict], start: float, end: float, max_chars: int = 2500) -> str:
    """Folientexte der Folien, die im Abschnitt [start, end) erstmals erscheinen (fuer den Suchindex)."""
    parts, used = [], 0
    for s in slides:
        if start <= s["start"] < end and s.get("text"):
            t = s["text"].replace("\n", " · ")[:700]
            parts.append(f"[Folie {s['n']}, {int(s['start'] // 60):02d}:{int(s['start'] % 60):02d}] {t}")
            used += len(parts[-1])
            if used > max_chars:
                break
    return "\n".join(parts)


# --------------------------------------------------------------------------- Dateien: Umwandeln, Bilder, Seiten

def to_pdf(src: str | Path, work: str | Path, timeout: float = 600) -> Path:
    """Office-Datei mit LibreOffice (ohne Oberflaeche) in PDF umwandeln -> Pfad der PDF."""
    src, work = Path(src), Path(work)
    work.mkdir(parents=True, exist_ok=True)
    prof = work / "lo-profil"
    with tempfile.TemporaryDirectory(dir=work) as td:
        link = Path(td) / ("datei" + _ext(src.name))
        try:
            os.link(src, link)
        except OSError:
            shutil.copyfile(src, link)
        r = subprocess.run(["soffice", f"-env:UserInstallation=file://{prof}", "--headless", "--norestore",
                            "--nolockcheck", "--convert-to", "pdf", "--outdir", td, str(link)],
                           capture_output=True, timeout=timeout,
                           env={**os.environ, "HOME": str(work), "TMPDIR": td})
        pdf = Path(td) / "datei.pdf"
        if r.returncode != 0 or not pdf.exists() or pdf.stat().st_size < 200:
            raise MediaError("Umwandlung in PDF fehlgeschlagen: " + (r.stderr or b"").decode("utf-8", "replace")[-200:])
        dest = src.with_suffix(".umgewandelt.pdf")
        shutil.move(str(pdf), dest)
    return dest


def pdf_pages(pdf: str | Path) -> int:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    try:
        return len(doc)
    finally:
        doc.close()


def page_texts(pdf: str | Path, max_pages: int = 2000) -> list[str]:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    out = []
    try:
        for i in range(min(len(doc), max_pages)):
            pg = doc[i]
            tp = pg.get_textpage()
            out.append((tp.get_text_range() or "").replace("\r", "").strip())
            tp.close()
            pg.close()
    finally:
        doc.close()
    return out


def render_page(pdf: str | Path, page: int, width: int = 1400) -> tuple[bytes, int, int]:
    """Seite (1-basiert) als JPEG; Hoch- und Querformat auf hoechstens width x 1.5*width begrenzt."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    try:
        if not 1 <= page <= len(doc):
            raise MediaError(f"Seite {page} gibt es nicht (1-{len(doc)}).")
        pg = doc[page - 1]
        w, h = pg.get_size()
        scale = min(width / max(1.0, w), width * 1.5 / max(1.0, h), 4.0)
        img = pg.render(scale=scale).to_pil()
        pg.close()
    finally:
        doc.close()
    return jpeg_bytes(img, max_side=2100, quality=80), img.width, img.height


def extract_images(pdf: str | Path, out_dir: str | Path, max_images: int = MAX_IMAGES) -> tuple[list[dict], int]:
    """Eingebettete Bilder -> JPEGs. Gleiche Bilder einmal (mit allen Seiten); Bilder auf >= 3 Seiten (Logo,
    Hintergrund) und seitenfuellende Bilder ohne eigenen Inhalt (Scan-Seiten) weglassen. -> (Bilder, Seitenzahl)"""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf))
    found: dict[str, dict] = {}
    order: list[str] = []
    try:
        pages = len(doc)
        for i in range(pages):
            pg = doc[i]
            pw, ph = pg.get_size()
            text_len = 0
            try:
                tp = pg.get_textpage()
                text_len = len((tp.get_text_range() or "").strip())
                tp.close()
            except Exception:  # noqa: BLE001
                pass
            for obj in pg.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=6):
                try:
                    w, h = obj.get_px_size()
                    if w < MIN_IMG_PX or h < MIN_IMG_PX or w * h < MIN_IMG_AREA:
                        continue
                    left, bottom, right, top = obj.get_bounds()
                    cover = max(0.0, (right - left) * (top - bottom)) / max(1.0, pw * ph)
                    if cover > 0.92 and text_len < 40:          # Scan-Seite: Text kommt aus der Seiten-OCR
                        continue
                    if w * h > MAX_IMG_PIXELS:                  # Riesenbild: nicht dekodieren (Speicher)
                        continue
                    img = obj.get_bitmap(render=False).to_pil()
                except Exception:  # noqa: BLE001 - exotische Kodierung: Bild auslassen
                    continue
                key = hashlib.sha1(img.tobytes()).hexdigest()[:16]
                if key in found:
                    if i + 1 not in found[key]["pages"]:
                        found[key]["pages"].append(i + 1)
                    del img
                    continue
                if len(order) >= max_images:
                    del img
                    continue
                # sofort verkleinert schreiben: nie alle Bilder in voller Groesse gleichzeitig im Speicher
                (out / f"{key}.jpg").write_bytes(jpeg_bytes(img, max_side=1600, quality=84))
                del img
                found[key] = {"sha": key, "pages": [i + 1], "w": w, "h": h}
                order.append(key)
            pg.close()
    finally:
        doc.close()
    items = []
    for key in order:
        it = found[key]
        name = f"{key}.jpg"
        if len(it["pages"]) >= 3:                          # Logo/Hintergrund/Fusszeile
            (out / name).unlink(missing_ok=True)
            continue
        items.append({**it, "path": name})
    items.sort(key=lambda x: (x["pages"][0], order.index(x["sha"])))
    for n, it in enumerate(items, 1):
        it["n"] = n
    return items, pages


# --------------------------------------------------------------------------- Datenbank

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS files (
    url TEXT PRIMARY KEY, doc_url TEXT, scope TEXT, title TEXT, filename TEXT, path TEXT, size INTEGER,
    timemodified INTEGER, cached REAL, status TEXT NOT NULL DEFAULT 'queued', priority INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT, pdf_path TEXT, pages INTEGER, images TEXT, processed REAL);
CREATE INDEX IF NOT EXISTS files_doc ON files(doc_url);
CREATE INDEX IF NOT EXISTS files_queue ON files(status, priority);
"""


class MedienDB:
    def __init__(self, path: str = DB_PATH, cache_dir: str = CACHE_DIR, images_dir: str = IMAGES_DIR):
        self.path = path
        self.cache_dir = Path(cache_dir)
        self.images_dir = Path(images_dir)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=60)
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA busy_timeout=60000")
        self.db.row_factory = sqlite3.Row

    def q(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.db.execute(sql, args).fetchone()

    def x(self, sql: str, args: tuple | list = ()) -> int:
        with self._lock:
            return self.db.execute(sql, args).rowcount

    # -- Zwischenspeicher
    def total_bytes(self) -> int:
        r = self.one("SELECT COALESCE(SUM(size), 0) s FROM files")
        return int(r["s"]) if r else 0

    def is_cached(self, url: str, timemodified: int | None = None) -> bool:
        r = self.one("SELECT path, timemodified FROM files WHERE url=?", (norm_url(url),))
        if not r or not r["path"] or not Path(r["path"]).exists():
            return False
        return timemodified is None or int(r["timemodified"] or 0) == int(timemodified or 0)

    def put(self, url: str, src: str | Path, *, doc_url: str, scope: str, title: str, filename: str,
            timemodified: int, max_bytes: int | None = None) -> bool:
        """Datei (wird verschoben) im Zwischenspeicher ablegen; geaenderte Dateien neu auswerten. -> abgelegt?"""
        url, src = norm_url(url), Path(src)
        size = src.stat().st_size
        old = self.one("SELECT * FROM files WHERE url=?", (url,))
        if max_bytes is not None and not old and self.total_bytes() + size > max_bytes:
            log.warning("Datei-Zwischenspeicher voll - %s nicht abgelegt", filename[:60])
            return False
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(url.encode()).hexdigest()[:24]
        dest = self.cache_dir / f"{key}{_ext(filename) or '.bin'}"
        shutil.move(str(src), dest)
        os.chmod(dest, 0o600)
        same = old and int(old["timemodified"] or 0) == int(timemodified or 0) and old["status"] == "done"
        with self._lock:
            if old and not same and old["pdf_path"] and old["pdf_path"] != str(dest):
                Path(old["pdf_path"]).unlink(missing_ok=True)
            self.db.execute(
                "INSERT INTO files (url, doc_url, scope, title, filename, path, size, timemodified, cached, status) "
                "VALUES (?,?,?,?,?,?,?,?,?,'queued') ON CONFLICT(url) DO UPDATE SET doc_url=excluded.doc_url, "
                "scope=excluded.scope, title=excluded.title, filename=excluded.filename, path=excluded.path, "
                "size=excluded.size, timemodified=excluded.timemodified, cached=excluded.cached"
                + ("" if same else ", status='queued', attempts=0, error=NULL, pdf_path=NULL, images=NULL, pages=NULL"),
                (url, doc_url, scope, title, filename, str(dest), size, int(timemodified or 0), time.time()))
        return True

    def files_for(self, url: str) -> list[sqlite3.Row]:
        u = norm_url(url)
        return self.q("SELECT * FROM files WHERE url=? OR doc_url=? ORDER BY filename", (u, u))

    def file(self, url: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM files WHERE url=?", (norm_url(url),))

    def has_media(self, url: str) -> bool:
        u = norm_url(url)
        return self.one("SELECT 1 FROM files WHERE (url=? OR doc_url=?) AND path IS NOT NULL LIMIT 1", (u, u)) is not None

    def request(self, url: str) -> None:
        # nach Absturz (Speicher) gesperrte Dateien bleiben gesperrt, sonst faengt der Absturz von vorn an
        self.x("UPDATE files SET priority=10, attempts=0, status=CASE WHEN status='failed' THEN 'queued' ELSE status "
               "END WHERE url=? AND status!='done' AND COALESCE(error,'') NOT LIKE 'Abbruch%'", (norm_url(url),))

    # -- Warteschlange (Hintergrund-Dienst)
    def claim(self) -> sqlite3.Row | None:
        with self._lock:
            r = self.db.execute("SELECT * FROM files WHERE status='queued' AND path IS NOT NULL "
                                "ORDER BY priority DESC, cached LIMIT 1").fetchone()
            if r:
                self.db.execute("UPDATE files SET status='running', attempts=attempts+1 WHERE url=?", (r["url"],))
            return r

    def reset_running(self, max_crashes: int = 2) -> int:
        """Nach Neustart: unterbrochene Auswertungen zurueck in die Warteschlange; wer schon beim
        max_crashes-ten Versuch war (Absturz, z. B. Speichergrenze), wird gesperrt statt endlos neu begonnen."""
        return self.x("UPDATE files SET status=CASE WHEN attempts>=? THEN 'failed' ELSE 'queued' END, "
                      "error=CASE WHEN attempts>=? THEN ? ELSE error END, priority=0 WHERE status='running'",
                      (max_crashes, max_crashes, CRASH_ABORT))

    def done(self, url: str, *, pdf_path: str | None, pages: int, images: list[dict]) -> None:
        self.x("UPDATE files SET status='done', priority=0, error=NULL, pdf_path=?, pages=?, images=?, processed=? "
               "WHERE url=?", (pdf_path, pages, json.dumps(images, ensure_ascii=False), time.time(), url))

    def fail(self, url: str, error: str, max_attempts: int = 3) -> None:
        # attempts zaehlt claim() schon hoch
        self.x("UPDATE files SET attempts=MAX(attempts, 1), error=?, status=CASE WHEN MAX(attempts, 1)>=? THEN 'failed' "
               "ELSE 'queued' END, priority=0 WHERE url=?", (error[:300], max_attempts, url))

    def remove(self, url: str) -> None:
        r = self.file(url)
        if not r:
            return
        for p in (r["path"], r["pdf_path"]):
            if p:
                Path(p).unlink(missing_ok=True)
        shutil.rmtree(self.images_dir / hashlib.sha1(r["url"].encode()).hexdigest()[:24], ignore_errors=True)
        self.x("DELETE FROM files WHERE url=?", (r["url"],))

    def image_dir(self, url: str) -> Path:
        return self.images_dir / hashlib.sha1(norm_url(url).encode()).hexdigest()[:24]

    def stats(self) -> dict:
        st = {r["status"]: r["n"] for r in self.q("SELECT status, COUNT(*) n FROM files GROUP BY status")}
        return {"files": sum(st.values()), "by_status": st, "cache_gb": round(self.total_bytes() / 1e9, 2)}


def image_to_pdf(src: Path) -> tuple[Path, "object"]:
    """Bilddatei -> einseitige PDF daneben (Seitenansicht wie bei Dokumenten) + verkleinertes Bild (PIL)."""
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im.seek(0)
        img = ImageOps.exif_transpose(im).convert("RGB")
    img.thumbnail((2400, 2400))
    dest = src.with_suffix(".umgewandelt.pdf")
    img.save(dest, "PDF", resolution=150.0)
    os.chmod(dest, 0o600)
    return dest, img


def pdf_for(row) -> Path | None:
    """PDF-Fassung einer zwischengespeicherten Datei (PDF selbst oder Umwandlung), sonst None."""
    if not row or not row["path"]:
        return None
    if _ext(row["filename"] or row["path"]) == ".pdf" and Path(row["path"]).exists():
        return Path(row["path"])
    if row["pdf_path"] and Path(row["pdf_path"]).exists():
        return Path(row["pdf_path"])
    return None


# --------------------------------------------------------------------------- Auswertung einer Datei (Dienst)

def process_file(db: MedienDB, wissen, row, work: str | Path, ocr_images: bool = True,
                 ocr_budget_s: float = 600) -> dict:
    """Umwandeln (Office), Bilder herausziehen, Text in Bildern lesen, Eintrag '#medien' in der Wissensbasis."""
    from .wissen import PRIVATE_PREFIX, moodle_doc_scope, personal_data
    src = Path(row["path"])
    if not src.exists():
        raise MediaError("Datei fehlt im Zwischenspeicher")
    ext = _ext(row["filename"] or src.name)
    imgdir = db.image_dir(row["url"])
    tmpdir = imgdir.with_name(imgdir.name + ".neu")
    shutil.rmtree(tmpdir, ignore_errors=True)
    if ext in IMAGE_EXT:            # Bilddatei: das Bild ist Seite 1 und Bild 1
        pdf, img = image_to_pdf(src)
        tmpdir.mkdir(parents=True, exist_ok=True)
        (tmpdir / "bild.jpg").write_bytes(jpeg_bytes(img, max_side=1600, quality=86))
        images = [{"n": 1, "pages": [1], "w": img.width, "h": img.height, "path": "bild.jpg"}]
        pages = 1
        if ocr_images and img.width >= 200 and img.height >= 120:
            images[0]["text"] = ocr(img, thorough=True)
    else:
        pdf = src if ext == ".pdf" else None
        if pdf is None:
            if ext not in CONVERT_EXT:
                raise MediaError(f"Dateityp {ext} wird nicht ausgewertet")
            pdf = to_pdf(src, work)
        images, pages = extract_images(pdf, tmpdir)
    deadline = time.monotonic() + ocr_budget_s
    if ocr_images and ext not in IMAGE_EXT:
        from PIL import Image
        for it in images:
            if time.monotonic() > deadline:
                break
            if it["w"] >= 200 and it["h"] >= 120:
                with Image.open(tmpdir / it["path"]) as im:
                    it["text"] = ocr(im)
    shutil.rmtree(imgdir, ignore_errors=True)
    tmpdir.rename(imgdir) if tmpdir.exists() else imgdir.mkdir(parents=True, exist_ok=True)
    # Wissensbasis: Text nach Umwandlung (alte .ppt/.pps/.doc haben sonst keinen) + Text in Abbildungen
    parts = []
    if ext in TEXTLESS_EXT:
        for i, t in enumerate(page_texts(pdf), 1):
            if t.strip():
                parts.append(f"[Seite {i}] {re.sub(r'[ \t]+', ' ', t).strip()}")
    img_txt = [f"[Bild {it['n']}, S. {','.join(map(str, it['pages']))}] {it['text'].replace(chr(10), ' · ')}"
               for it in images if len(it.get("text") or "") >= 12]
    if img_txt:
        parts.append("Text in Abbildungen (automatische Texterkennung):\n" + "\n".join(img_txt))
    murl = row["url"] + MEDIA_SUFFIX
    scope = row["scope"] or ""
    text = f"Inhalt der Datei {row['filename']} (aus der Datei gewonnen):\n" + "\n".join(parts)
    moodle = scope.startswith("moodle:") or scope.startswith(PRIVATE_PREFIX)
    if moodle:
        cid = int(scope.split(":", 1)[1])
        scope, source = moodle_doc_scope(cid, text), f"medien:{cid}"
    else:
        source = MEDIA_SOURCE.get(scope)
        if source and personal_data(text):       # Daten anderer Studierender: nicht fuer alle in den Index
            source = None
    title = row["title"] or row["filename"]
    if row["filename"] and not title.endswith(row["filename"]):
        title = f"{title} › {row['filename']}"
    if parts and wissen is not None and source:
        wissen.upsert(url=murl, scope=scope, source=source, title=f"{title} (Seiten/Bilder)", text=text,
                      kind="dateiinhalt", lastmod=str(row["timemodified"] or ""))
        parent = wissen.get(row["doc_url"] or "")
        if parent and parent["modified"]:
            with wissen._lock:
                wissen.db.execute("UPDATE docs SET modified=? WHERE url=?", (parent["modified"], murl))
    elif wissen is not None:
        with wissen._lock:
            wissen.db.execute("DELETE FROM docs WHERE url=?", (murl,))
    db.done(row["url"], pdf_path=str(pdf) if pdf != src else None, pages=pages, images=images)
    return {"pages": pages, "images": len(images), "image_texts": len(img_txt), "converted": pdf != src}


def cleanup(db: MedienDB, wissen) -> int:
    """Dateien, deren Moodle-Eintrag aus dem Index verschwunden ist, samt Bildern und '#medien'-Eintrag entfernen."""
    n = 0
    for r in db.q("SELECT url, doc_url FROM files"):
        if wissen.get(r["doc_url"] or "") or wissen.get(r["url"]):
            continue
        with wissen._lock:
            wissen.db.execute("DELETE FROM docs WHERE url=?", (r["url"] + MEDIA_SUFFIX,))
        db.remove(r["url"])
        n += 1
    with wissen._lock:
        orphans = [x[0] for x in wissen.db.execute("SELECT url FROM docs WHERE kind='dateiinhalt'")]
    for u in orphans:
        if not db.file(u[: -len(MEDIA_SUFFIX)] if u.endswith(MEDIA_SUFFIX) else u):
            with wissen._lock:
                wissen.db.execute("DELETE FROM docs WHERE url=?", (u,))
            n += 1
    return n
