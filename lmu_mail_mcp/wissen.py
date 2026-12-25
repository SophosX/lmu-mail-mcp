"""Gebuendelte Wissensbasis fuer Medizinstudierende: Volltextsuche (SQLite FTS5) ueber

* scope "public"        - oeffentliche Seiten + PDFs (Fakultaet, MeCuM+, LMU zentral, Fachschaft, IMPP, LPA, AEApprO, ...)
                           -> woechentlicher Crawl (systemd-Timer), Quellen in deploy/wissen_quellen.json
* scope "oc"            - Infoseiten/PDFs im OC (nur mit Login + MWN) -> wird mit dem Zugang einer Person mit
                           OC-Zugriff aktualisiert und nur an Personen mit OC-Zugriff ausgegeben
* scope "moodle:<id>"   - Inhalte eines Med.Moodle-Kurses -> nur fuer Personen, die in diesem Kurs eingeschrieben sind

Crawler: hoeflich (robots.txt, 1 Anfrage/s pro Host, bedingte Abrufe), nur erlaubte Pfade.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import deque
from pathlib import Path
from typing import Callable, Iterable

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # sehr lange Warnungen bei exotischen PDFs
log = logging.getLogger("lmu_mail_mcp.wissen")
DB_PATH = "/var/lib/lmu-mail-mcp/wissen.db"
SOURCES_PATH = Path(__file__).resolve().parent.parent / "deploy" / "wissen_quellen.json"
UA = "LMU-Bruecke-Wissen/1.0 (+https://lmu-mail.alexanderfesl.com; Wissenssuche fuer Medizinstudierende)"
MAX_TEXT = 300_000
MAX_DOC_BYTES = 25 * 1024 * 1024
# Moodle ist seit 2026-12-21 fuer alle angemeldeten Personen durchsuchbar (Betreiber-Entscheidung). Ausnahme:
# Dokumente mit Daten anderer Studierender (Matrikelnummer-/Mail-Listen, z. B. Klausurergebnisse, Hoersaal- oder
# Gruppeneinteilungen) liegen in 'moodle-privat:<id>' und bleiben bei den Eingeschriebenen des Kurses.
PRIVATE_PREFIX = "moodle-privat:"
_MATRIKEL = re.compile(r"(?<![\d.,/-])0?1\d{7}(?![\d.,/-])")
_ROW_ID = re.compile(r"^\s*\d{7,9}\b", re.M)
_CAMPUS_MAIL = re.compile(r"[\w.+-]+@campus\.lmu\.de", re.I)
# Datei-Zwischenspeicher (medien.MedienDB; setzt die App): Moodle-Dateien fuer Seitenansicht/Bilder/Download
MEDIA = None
MEDIA_MAX_BYTES = 40 * 10**9
PDF_HOSTS = ("cms-cdn.lmu.de",)
PDF_PATH_OK = ("/media/",)   # alle LMU-CDN-PDFs, die von erlaubten Seiten verlinkt sind (z. B. MeCuM+-Downloads)
SKIP_EXT = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".mp4", ".mp3", ".zip", ".css", ".js",
            ".ics", ".xml", ".rss", ".woff", ".woff2", ".ttf", ".xlsx", ".xls")

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS docs (
    id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, scope TEXT NOT NULL, source TEXT NOT NULL,
    title TEXT, text TEXT, kind TEXT, fetched REAL, etag TEXT, lastmod TEXT, hash TEXT, seen REAL, modified TEXT);
CREATE INDEX IF NOT EXISTS docs_scope ON docs(scope, source);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(title, text, content='docs', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS docs_ai AFTER INSERT ON docs BEGIN
  INSERT INTO docs_fts(rowid, title, text) VALUES (new.id, new.title, new.text); END;
CREATE TRIGGER IF NOT EXISTS docs_ad AFTER DELETE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text); END;
CREATE TRIGGER IF NOT EXISTS docs_au AFTER UPDATE ON docs BEGIN
  INSERT INTO docs_fts(docs_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text);
  INSERT INTO docs_fts(rowid, title, text) VALUES (new.id, new.title, new.text); END;
CREATE TABLE IF NOT EXISTS ki_signals (terms TEXT NOT NULL, url TEXT NOT NULL, shown INTEGER NOT NULL DEFAULT 0,
    cited INTEGER NOT NULL DEFAULT 0, updated REAL, PRIMARY KEY (terms, url));
CREATE TABLE IF NOT EXISTS moodle_courses (cid INTEGER PRIMARY KEY, name TEXT, open INTEGER NOT NULL DEFAULT 0,
    method TEXT, checked REAL);
CREATE TABLE IF NOT EXISTS shares (scope TEXT NOT NULL, email TEXT NOT NULL, added REAL, PRIMARY KEY (scope, email));
CREATE TABLE IF NOT EXISTS runs (source TEXT PRIMARY KEY, started REAL, finished REAL, pages INTEGER,
    changed INTEGER, errors INTEGER, note TEXT);
"""


# --------------------------------------------------------------------------- Datenbank
class WissenDB:
    def __init__(self, path: str = DB_PATH, readonly: bool = False):
        self.path = path
        self._lock = threading.RLock()
        if readonly:
            self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False, timeout=30)
        else:
            self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=60)
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(docs)")}
            if "modified" not in cols:
                self.db.execute("ALTER TABLE docs ADD COLUMN modified TEXT")
        self.db.row_factory = sqlite3.Row

    def get(self, url: str) -> sqlite3.Row | None:
        with self._lock:
            return self.db.execute("SELECT * FROM docs WHERE url=?", (url,)).fetchone()

    def upsert(self, *, url: str, scope: str, source: str, title: str, text: str, kind: str, etag: str = "",
               lastmod: str = "") -> bool:
        """True, wenn neu oder geaendert."""
        text = (text or "")[:MAX_TEXT]
        h = hashlib.sha256((title + "\n" + text).encode()).hexdigest()
        now = time.time()
        with self._lock:
            row = self.db.execute("SELECT id, hash FROM docs WHERE url=?", (url,)).fetchone()
            if row and row["hash"] == h:
                self.db.execute("UPDATE docs SET seen=?, fetched=?, etag=?, lastmod=?, scope=?, source=? WHERE id=?",
                                (now, now, etag, lastmod, scope, source, row["id"]))
                return False
            if row:
                self.db.execute("UPDATE docs SET scope=?, source=?, title=?, text=?, kind=?, fetched=?, etag=?, "
                                "lastmod=?, hash=?, seen=? WHERE id=?",
                                (scope, source, title, text, kind, now, etag, lastmod, h, now, row["id"]))
            else:
                self.db.execute("INSERT INTO docs (url, scope, source, title, text, kind, fetched, etag, lastmod, "
                                "hash, seen) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (url, scope, source, title, text, kind, now, etag, lastmod, h, now))
            return True

    def rows_by_id(self, ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        with self._lock:
            return {r["id"]: dict(r) for r in self.db.execute(
                "SELECT id, url, title, scope, source, kind, fetched, modified, lastmod, text FROM docs WHERE id IN (%s)"
                % ",".join("?" * len(ids)), ids)}

    def touch(self, url: str) -> None:
        with self._lock:
            self.db.execute("UPDATE docs SET seen=? WHERE url=?", (time.time(), url))

    def prune(self, source: str, older_than: float) -> int:
        with self._lock:
            return self.db.execute("DELETE FROM docs WHERE source=? AND seen<?", (source, older_than)).rowcount

    def run(self, source: str, **kw) -> None:
        with self._lock:
            self.db.execute("INSERT OR IGNORE INTO runs (source) VALUES (?)", (source,))
            cols = ", ".join(f"{k}=?" for k in kw)
            self.db.execute(f"UPDATE runs SET {cols} WHERE source=?", (*kw.values(), source))

    # -- Lernsignale: welche Quellen hat die KI fuer welche Begriffe tatsaechlich zitiert (anonym, ohne Person) --
    def record_signals(self, terms: str, shown: list[str], cited: list[str]) -> None:
        if not terms:
            return
        now = time.time()
        with self._lock:
            for u in dict.fromkeys(shown):
                self.db.execute("INSERT INTO ki_signals (terms, url, shown, cited, updated) VALUES (?,?,1,?,?) "
                                "ON CONFLICT(terms, url) DO UPDATE SET shown=shown+1, cited=cited+excluded.cited, "
                                "updated=excluded.updated", (terms, u, 1 if u in cited else 0, now))

    def signals_for(self, terms: str) -> dict[str, tuple[int, int]]:
        """url -> (gezeigt, zitiert), zusammengefasst ueber Anfragen mit aehnlichen Begriffen (Jaccard >= 0.5)."""
        want = set(terms.split("|")) - {""}
        if not want:
            return {}
        like = " OR ".join("terms LIKE ?" for _ in want)
        with self._lock:
            rows = self.db.execute(f"SELECT terms, url, shown, cited FROM ki_signals WHERE {like}",
                                   [f"%{t}%" for t in want]).fetchall()
        out: dict[str, list[int]] = {}
        for r in rows:
            have = set(r["terms"].split("|"))
            if len(want & have) / len(want | have) >= 0.5:
                agg = out.setdefault(r["url"], [0, 0])
                agg[0] += r["shown"]
                agg[1] += r["cited"]
        return {u: (a[0], a[1]) for u, a in out.items()}

    def set_course(self, cid: int, name: str, open_: bool, method: str) -> None:
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO moodle_courses VALUES (?,?,?,?,?)",
                            (cid, name, 1 if open_ else 0, method, time.time()))

    def open_courses(self) -> list[int]:
        with self._lock:
            return [r[0] for r in self.db.execute("SELECT cid FROM moodle_courses WHERE open=1")]

    def moodle_scopes(self, max_age_s: float = 300) -> list[str]:
        """Alle indexierten Moodle-Kurse (scope 'moodle:<id>'), 5 min zwischengespeichert."""
        cache = getattr(self, "_moodle_scopes", None)
        if cache and time.time() - cache[0] < max_age_s:
            return cache[1]
        with self._lock:
            rows = [r[0] for r in self.db.execute("SELECT DISTINCT scope FROM docs WHERE scope GLOB 'moodle:*'")]
        self._moodle_scopes = (time.time(), rows)
        return rows

    def course_info(self, cid: int) -> dict | None:
        with self._lock:
            r = self.db.execute("SELECT * FROM moodle_courses WHERE cid=?", (cid,)).fetchone()
        return dict(r) if r else None

    def share(self, scope: str, email: str) -> None:
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO shares VALUES (?,?,?)", (scope, email.lower(), time.time()))

    def unshare(self, scope: str, email: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM shares WHERE scope=? AND email=?", (scope, email.lower()))

    def shared_scopes(self, email: str) -> list[str]:
        with self._lock:
            return [r[0] for r in self.db.execute("SELECT scope FROM shares WHERE email=?", (email.lower(),))]

    def search_altfragen(self, query: str, scopes: list[str], *, subject: str | None, limit: int) -> list[dict]:
        scopes = [x for x in scopes if x.startswith("altfragen:")]
        if not scopes:
            return []
        groups = query_groups(query)
        sql_base = ("SELECT d.url, d.title, d.text, d.lastmod, d.scope, bm25(docs_fts, 3.0, 1.0) AS score FROM docs_fts "
                    "JOIN docs d ON d.id = docs_fts.rowid WHERE docs_fts MATCH ? AND d.scope IN (%s)"
                    % ",".join("?" * len(scopes)))
        out: list[dict] = []
        for mode in ("and", "or"):
            if not groups:
                break
            args: list = [fts_query(groups, mode), *scopes]
            sql = sql_base
            if subject:
                sql += " AND json_extract(d.lastmod, '$.subject') LIKE ?"
                args.append(f"%{subject}%")
            sql += " ORDER BY score LIMIT ?"
            args.append(limit)
            with self._lock:
                try:
                    out = [dict(r) for r in self.db.execute(sql, args)]
                except sqlite3.OperationalError:
                    out = []
            if out or len(groups) == 1:
                break
        return out

    def altfragen_subjects(self, scopes: list[str]) -> list[dict]:
        scopes = [x for x in scopes if x.startswith("altfragen:")]
        if not scopes:
            return []
        with self._lock:
            return [dict(r) for r in self.db.execute(
                "SELECT json_extract(lastmod,'$.subject') AS subject, COUNT(*) AS questions, "
                "COUNT(DISTINCT json_extract(lastmod,'$.topic')) AS topics, MIN(modified) AS oldest, MAX(modified) AS newest "
                "FROM docs WHERE scope IN (%s) GROUP BY subject ORDER BY subject" % ",".join("?" * len(scopes)), scopes)]

    def runs(self) -> dict[str, dict]:
        with self._lock:
            return {r["source"]: dict(r) for r in self.db.execute("SELECT * FROM runs")}

    def stats(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(
                "SELECT source, scope, COUNT(*) docs, SUM(kind='pdf') pdfs, MAX(fetched) last FROM docs "
                "GROUP BY source, scope ORDER BY source")]

    def search(self, query: str, scopes: Iterable[str], *, source: str | None = None, limit: int = 10) -> list[dict]:
        scopes = list(scopes)
        if not scopes:
            return []
        groups = query_groups(query)
        if not groups:
            return []
        out: list[dict] = []
        seen: set[str] = set()
        for mode in (("and", "or") if len(groups) > 1 else ("and",)):
            sql = ("SELECT d.url, d.title, d.scope, d.source, d.kind, d.fetched, d.modified, "
                   "snippet(docs_fts, 1, '«', '»', ' … ', 28) AS snip, bm25(docs_fts, 8.0, 1.0) AS score "
                   "FROM docs_fts JOIN docs d ON d.id = docs_fts.rowid WHERE docs_fts MATCH ? AND d.scope IN (%s)"
                   % ",".join("?" * len(scopes)))
            args: list = [fts_query(groups, mode), *scopes]
            if source:
                sql += " AND d.source = ?"
                args.append(source)
            sql += " ORDER BY score LIMIT ?"
            args.append(limit)
            with self._lock:
                try:
                    rows = [dict(r) for r in self.db.execute(sql, args)]
                except sqlite3.OperationalError as ex:
                    log.warning("FTS-Fehler: %s", ex)
                    rows = []
            for r in rows:
                if r["url"] not in seen and len(out) < limit:
                    seen.add(r["url"])
                    r["mode"] = mode if len(groups) > 1 else "and"
                    out.append(r)
            if len(out) >= min(limit, 3):
                break
        return out


# --------------------------------------------------------------------------- Anfrage-Aufbereitung (natuerliche Fragen)
STOPWORDS = set("""a ab aber alle allem allen aller als also am an auch auf aus bei beim bin bis bist bitte da dabei damit
dann darf das dass dein deine dem den denn der des dich die dies diese diesem diesen dieser dieses dir doch dort du
durch duerfen dürfen eigentlich ein eine einem einen einer eines er es etwas euch euer fuer für ganz gar genau gerne
gibt gibts hab habe haben hat hatte haette hätte her hier hin ich ihr ihre im immer in ins ist ja jede jedem jeden jeder
jetzt kann kannst kein keine koennen können koennte könnte man mal mehr mein meine meinem meinen meiner mich mir mit
moechte möchte muss musst muessen müssen nach nicht noch nun nur ob oder ohne schon sehr sein seine sich sie sind so
soll sollte ueber über um und uns unser unter viel viele vielen vom von vor war was weil welche welchem welchen welcher
welches wenn wer werde werden wie wieder will wir wird wo wohin woher worden wurde wuerde würde zu zum zur zwischen wann
bekomme bekommen kriege krieg finde finden gilt gelten mache machen wurden worauf womit wofuer wofür lmu muenchen münchen
sehe sehen siehst nehme nehmen gebe geben brauche brauchen braucht steht stehen tun weiss weiß wissen erfahre erfahren
statt fuers fürs nach naechste nächste naechsten nächsten insgesamt eigentlich ueberhaupt überhaupt denn eher
the a an of to in for is are what how when where who can i do""".split())

SYNONYMS = [
    (("pj", "praktisch", "tertial"), ["pj", "\"praktisches jahr\"", "\"praktischen jahr\"", "tertial*"]),
    (("m1", "physikum"), ["m1", "physikum", "\"ersten abschnitt\"", "\"erster abschnitt\""]),
    (("m2",), ["m2", "\"zweiten abschnitt\"", "\"zweiter abschnitt\""]),
    (("m3",), ["m3", "\"dritten abschnitt\"", "\"dritter abschnitt\""]),
    (("examen", "staatsexam"), ["examen", "staatsexam*", "\"aerztlichen pruefung\"", "\"ärztlichen prüfung\""]),
    (("einseh", "einsicht", "akteneinsicht"), ["einsicht*", "akteneinsicht*", "einseh*"]),
    (("examensbogen", "antwortbogen", "antwortbeleg", "pruefungsbogen", "prüfungsbogen"),
     ["antwortbeleg*", "antwortbogen*", "examensbogen*", "pruefungsheft*", "prüfungsheft*"]),
    (("rueckmeld", "rückmeld", "zurueckmeld", "zurückmeld"), ["rueckmeld*", "rückmeld*", "zurueckmeld*", "zurückmeld*"]),
    (("urlaubssem", "beurlaub", "freisemester"), ["beurlaub*", "urlaubssemester*", "freisemester*"]),
    (("scheine", "schein", "leistungsnachweis"), ["leistungsnachweis*", "schein*", "bescheinigung*"]),
    (("fehltag", "fehlzeit"), ["fehltag*", "fehlzeit*"]),
    (("anmeld", "melden"), ["anmeld*", "antrag*", "zulassung*", "meldefrist*", "bewerb*", "buchung*"]),
    (("bewerb",), ["bewerb*", "anmeld*", "buchung*"]),
    (("anerkann", "anerkenn", "anrechn"), ["anerkenn*", "anerkannt*", "anrechn*"]),
    (("ansprechp", "kontakt", "zustaendig", "zuständig"), ["ansprechp*", "kontakt*", "zustaendig*", "zuständig*"]),
    (("ausland",), ["ausland*", "erasmus", "exchange", "lmuexchange"]),
    (("beantrag", "antrag"), ["antrag*", "beantrag*"]),
    (("frist", "deadline", "stichtag"), ["frist*", "termin*", "stichtag*", "deadline"]),
    (("kosten", "gebuehr", "gebühr"), ["kosten", "gebuehr*", "gebühr*"]),
    (("bescheinig", "nachweis"), ["bescheinig*", "nachweis*"]),
    (("approbation",), ["approbation*"]),
]
_SUFFIX = re.compile(r"(ungen|ung|en|er|es|e|n|s|t)$")
try:
    import snowballstemmer
    _STEM = snowballstemmer.stemmer("german")
except Exception:  # pragma: no cover
    _STEM = None


def _stem(w: str) -> str:
    if _STEM is not None:
        st = _STEM.stemWord(w)
        return st if len(st) >= 4 else w
    return _SUFFIX.sub("", w) if len(w) >= 6 else w


def query_groups(text: str) -> list[list[str]]:
    """Natuerliche Frage -> Begriffsgruppen (je Gruppe ODER, Gruppen untereinander UND)."""
    low = text.lower()
    if re.search(r"\bmeld\w*\b.*\bzur(ü|ue)ck\b", low):          # trennbares Verb: "melde ... zurueck"
        low = re.sub(r"\bmeld\w*\b", "rückmeldung", low)
        low = re.sub(r"\bzur(ü|ue)ck\b", " ", low)
    words = [w for w in re.findall(r"[\wäöüÄÖÜß\-]+", low) if len(w) > 1 and w not in STOPWORDS][:10]
    groups, seen = [], set()
    for w in words:
        syn = next((alts for keys, alts in SYNONYMS if any(w.startswith(k) for k in keys)), None)
        if syn:
            key = tuple(syn)
            if key in seen:
                continue
            seen.add(key)
            groups.append(list(syn))
            continue
        w = w.strip("-")
        if not w or w in seen:
            continue
        seen.add(w)
        stem = _stem(w) if len(w) >= 5 else w
        groups.append([f'"{stem}"*' if len(stem) >= 4 else f'"{w}"'])
    return groups


def fts_query(groups: list[list[str]], mode: str) -> str:
    parts = ["(" + " OR ".join(g) + ")" if len(g) > 1 else g[0] for g in groups]
    return (" AND " if mode == "and" else " OR ").join(parts)


# --------------------------------------------------------------------------- Extraktion
def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def extract_html(url: str, page: str) -> tuple[str, str, list[str]]:
    """-> (Titel, Haupttext, Links)"""
    from .mailbox import html_to_text
    t = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    title = _clean(t.group(1)) if t else url
    links = []
    for h in re.findall(r'<a\s[^>]*href=["\']([^"\'#]+)', page, re.I):
        h = html.unescape(h).strip()
        if h.startswith(("mailto:", "tel:", "javascript:")):
            continue
        links.append(urllib.parse.urljoin(url, h))
    body = page
    for pat in (r"<main\b.*?</main>", r'<div[^>]+(?:id|role)="(?:main|content|main-content)"[^>]*>.*',
                r'<article\b.*?</article>', r'id="main-content".*'):
        m = re.search(pat, page, re.S | re.I)
        if m and len(_clean(m.group(0))) > 200:
            body = m.group(0)
            break
    body = re.sub(r"<(script|style|nav|header|footer|noscript|form|svg)\b.*?</\1>", " ", body, flags=re.S | re.I)
    # Tabellenzellen trennen (sonst klebt "Sommersemester 2027" an "12. April 2027" -> Termine unlesbar)
    body = re.sub(r"</t([dh])>", r" | </t\1>", body, flags=re.I)
    body = re.sub(r"</tr>", "\n</tr>", body, flags=re.I)
    text = html_to_text(body)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    try:   # trafilatura erkennt den Haupttext meist sauberer (ohne Menues/Footer), sonst eigene Extraktion
        import trafilatura
        t2 = trafilatura.extract(page, url=url, include_comments=False, include_tables=True, favor_recall=True)
        if t2 and len(t2) >= max(200, len(text) * 0.4):
            text = t2.strip()
    except Exception:
        pass
    return title, text, links


def extract_pdf(data: bytes) -> tuple[str, str]:
    try:
        from .pdfdatei import offen
        with offen(data) as pdf:
            title = (pdf.get_metadata_dict().get("Title") or "").strip()
            text = "\n".join(pdf[i].get_textpage().get_text_range() for i in range(min(len(pdf), 300)))
        if text.strip():
            return title, text.replace("\r\n", "\n").replace("\r", "\n")
    except Exception:
        pass
    import logging as _lg
    _lg.getLogger("pypdf").setLevel(_lg.ERROR)
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    title = ""
    try:
        title = (r.metadata.title or "") if r.metadata else ""
    except Exception:
        pass
    return title, "\n".join((p.extract_text() or "") for p in r.pages[:300])


def decode_html(data: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I) or \
        re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', data[:4000], re.I)
    cs = m.group(1).decode() if m and isinstance(m.group(1), bytes) else (m.group(1) if m else "utf-8")
    try:
        return data.decode(cs, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def norm_url(u: str, keep_query: bool = False) -> str:
    p = urllib.parse.urlsplit(u)
    q = p.query if keep_query else ""
    path = p.path or "/"
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), path, q, ""))


# --------------------------------------------------------------------------- Crawler (oeffentlich)
class PublicFetcher:
    def __init__(self):
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}

    def allowed(self, url: str) -> bool:
        host = urllib.parse.urlsplit(url).netloc
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"https://{host}/robots.txt", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=20) as r:
                    rp.parse(r.read(500_000).decode("utf-8", "replace").splitlines())
            except Exception:
                rp = None
            self._robots[host] = rp
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(UA, url)

    def fetch(self, url: str, etag: str = "", lastmod: str = ""):
        host = urllib.parse.urlsplit(url).netloc
        wait = 1.0 - (time.time() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.time()
        hdr = {"User-Agent": UA, "Accept-Language": "de,en;q=0.5"}
        if etag:
            hdr["If-None-Match"] = etag
        if lastmod:
            hdr["If-Modified-Since"] = lastmod
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=40) as r:
                data = r.read(MAX_DOC_BYTES + 1)
                if len(data) > MAX_DOC_BYTES:
                    return 413, r.geturl(), "", b"", {}
                return r.status, r.geturl(), r.headers.get_content_type() or "", data, dict(r.headers)
        except urllib.error.HTTPError as ex:
            return ex.code, url, "", b"", {}
        except Exception:
            return 0, url, "", b"", {}


def _allowed_url(url: str, src: dict) -> str | None:
    """'page' fuer erlaubte Seiten, 'pdf' fuer erlaubte PDFs, sonst None."""
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or any(p.path.lower().endswith(x) for x in SKIP_EXT):
        return None
    if any(d in url for d in src.get("deny", [])):
        return None
    if any(re.search(rx, url, re.I) for rx in src.get("deny_regex", [])):
        return None
    is_pdf = p.path.lower().endswith(".pdf")
    if is_pdf and p.netloc in PDF_HOSTS and p.path.startswith(PDF_PATH_OK):
        return "pdf"
    for a in src.get("allow", []):
        if url.startswith(a):
            return "pdf" if is_pdf else "page"
    return None


def crawl_source(db: WissenDB, src: dict, fetcher: PublicFetcher, *, max_seconds: float = 3 * 3600,
                 log_fn: Callable[[str], None] = print) -> dict:
    sid, keep_q = src["id"], src.get("keep_query", False)
    started = time.time()
    db.run(sid, started=started, note="laeuft")
    queue = deque(norm_url(s, keep_q) for s in src["seeds"])
    seen: set[str] = set(queue)
    pages = changed = errors = 0
    max_pages = src.get("max_pages", 300)
    while queue and pages < max_pages and time.time() - started < max_seconds:
        url = queue.popleft()
        if not fetcher.allowed(url):
            continue
        old = db.get(url)
        # Bedingter Abruf nur fuer PDFs; HTML-Seiten werden immer geholt (wir brauchen ihre Links)
        cond = old is not None and old["kind"] == "pdf"
        status, final, ctype, data, hdr = fetcher.fetch(url, old["etag"] if cond else "", old["lastmod"] if cond else "")
        pages += 1
        if status == 304 and old:
            db.touch(url)
            continue
        if status != 200 or not data:
            errors += status not in (404, 410, 403)
            continue
        final = norm_url(final, keep_q)
        etag, lastmod = hdr.get("ETag", ""), hdr.get("Last-Modified", "")
        try:
            if ctype == "application/pdf" or data[:5] == b"%PDF-":
                title, text = extract_pdf(data)
                fname = urllib.parse.unquote(final.rsplit("/", 1)[-1])
                if not title or len(title) < 6 or re.search(r"\.(docx?|pdf|odt|indd|pptx?)$|^microsoft|^untitled|^titel",
                                                            title, re.I):
                    first = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) > 15), "")
                    title = f"{first[:90]} ({fname})" if first else fname
                kind, links = "pdf", []
            elif "html" in ctype:
                title, text, links = extract_html(final, decode_html(data, hdr.get("Content-Type", "")))
                kind = "page"
            else:
                continue
        except Exception as ex:  # noqa: BLE001
            errors += 1
            log_fn(f"  Fehler beim Auslesen {url}: {type(ex).__name__}")
            continue
        if any(d.lower() in title.lower() for d in src.get("deny_title", [])):
            text = ""   # fachfremde Seite (z. B. Approbation Apotheker) - nicht aufnehmen, Links aber folgen
        if len(text) >= 40:
            changed += db.upsert(url=final, scope="public", source=sid, title=title, text=text, kind=kind,
                                 etag=etag, lastmod=lastmod)
            with db._lock:
                db.db.execute("UPDATE docs SET modified=? WHERE url=?", (_doc_date(kind, data, hdr), final))
        for link in links:
            n = norm_url(link, keep_q)
            if n not in seen and _allowed_url(n, src):
                seen.add(n)
                queue.append(n)
    if pages and not queue or pages >= max_pages:
        removed = db.prune(sid, started - 60)
    else:
        removed = 0
    db.run(sid, finished=time.time(), pages=pages, changed=changed, errors=errors,
           note=f"ok, {removed} veraltete entfernt" + (" (Limit erreicht)" if pages >= max_pages else ""))
    log_fn(f"{sid}: {pages} abgerufen, {changed} neu/geaendert, {errors} Fehler, {removed} entfernt "
           f"({time.time() - started:.0f}s)")
    return {"source": sid, "pages": pages, "changed": changed, "errors": errors}


def load_sources() -> list[dict]:
    return json.loads(SOURCES_PATH.read_text())


# --------------------------------------------------------------------------- Google Drive (Studi-Drive)
GOOGLE_KEY_FILE = Path("/etc/lmu-mail-mcp/google.json")
DRIVE_API = "https://www.googleapis.com/drive/v3/files"
_EXPORT = {"application/vnd.google-apps.document": "text/plain",
           "application/vnd.google-apps.presentation": "text/plain",
           "application/vnd.google-apps.spreadsheet":
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


# Google-API-Schluessel sind auf die IPv4-Adresse des Servers beschraenkt -> googleapis.com immer per IPv4.
# Alle anderen: IPv4 zuerst, IPv6 nur als Rueckfall. urllib probiert die Adressen der Reihe nach mit vollem Zeitlimit;
# antwortet ein Server ueber IPv6 nicht (Med.Moodle am 2026-12-25), haengt sonst jeder Aufruf 60 s.
import socket as _socket  # noqa: E402
_orig_getaddrinfo = _socket.getaddrinfo


def _getaddrinfo_v4_zuerst(host, *args, **kwargs):
    res = _orig_getaddrinfo(host, *args, **kwargs)
    if isinstance(host, str) and host.endswith("googleapis.com"):
        v4 = [r for r in res if r[0] == _socket.AF_INET]
        return v4 or res
    return sorted(res, key=lambda r: r[0] != _socket.AF_INET)


_socket.getaddrinfo = _getaddrinfo_v4_zuerst


def google_key() -> str | None:
    try:
        return json.loads(GOOGLE_KEY_FILE.read_text()).get("api_key") or None
    except (OSError, ValueError):
        return None


def drive_file_id(url: str) -> str | None:
    m = re.search(r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)|docs\.google\.com/\w+/d/([A-Za-z0-9_-]+)", url or "")
    return (m.group(1) or m.group(2)) if m else None


def extract_xlsx(data: bytes, max_chars: int = 200000) -> str:
    """Excel als Text: je Blatt eine Ueberschrift, Zeilen als 'Zelle | Zelle | ...'."""
    import io
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out, n = [], 0
    for ws in wb.worksheets:
        out.append(f"## {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v).strip() for v in row]
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                line = " | ".join(cells)
                out.append(line)
                n += len(line)
                if n > max_chars:
                    break
    return "\n".join(out)


def drive_download_url(url: str) -> str | None:
    """Download-Link fuer den Browser der Person (Datei bleibt bei Google)."""
    fid = drive_file_id(url)
    if not fid:
        return None
    if "docs.google.com/spreadsheets" in url:
        return f"https://docs.google.com/spreadsheets/d/{fid}/export?format=xlsx"
    if "docs.google.com/document" in url:
        return f"https://docs.google.com/document/d/{fid}/export?format=pdf"
    if "docs.google.com/presentation" in url:
        return f"https://docs.google.com/presentation/d/{fid}/export/pdf"
    return f"https://drive.google.com/uc?export=download&id={fid}"


def drive_fetch(url: str, limit: int = 60 * 1024 * 1024) -> tuple[str, str, bytes]:
    """Datei ueber die Drive API laden (fuer ZIP-Downloads auf Wunsch der Person) -> (Name, Typ, Bytes)."""
    fid, key = drive_file_id(url), google_key()
    if not fid or not key:
        raise LookupError("Drive-Datei nicht verfuegbar.")

    def get(u: str, binary: bool):
        req = urllib.request.Request(f"{u}{'&' if '?' in u else '?'}key={key}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
        return data if binary else json.loads(data)
    meta = get(f"{DRIVE_API}/{fid}?fields=name,mimeType&supportsAllDrives=true", False)
    mt = meta.get("mimeType", "")
    if mt in _EXPORT:
        out = {"text/plain": "application/pdf"}.get(_EXPORT[mt], _EXPORT[mt])
        ext = ".xlsx" if mt.endswith("spreadsheet") else ".pdf"
        return meta["name"] + ext, out, get(f"{DRIVE_API}/{fid}/export?mimeType={urllib.parse.quote(out)}", True)
    return meta["name"], mt, get(f"{DRIVE_API}/{fid}?alt=media&supportsAllDrives=true", True)


_GOOGLE_RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "quotaExceeded"}
MAX_DRIVE_BACKOFF_S = 45 * 60
DRIVE_MEDIA_PER_RUN = 400       # so viele Dateien pro Nachtlauf zusaetzlich fuer Seitenansicht/Bilder laden
DRIVE_OCR_TOTAL_S = 90 * 60     # Texterkennung (Bild-PDFs) hoechstens 1,5 h pro Nachtlauf, Rest in den Folgenaechten      # hoechstens so lange pro Lauf auf Google warten, danach naechste Nacht


def _google_reason(ex: urllib.error.HTTPError) -> str:
    """Grund einer Google-API-Fehlerantwort (z. B. 'userRateLimitExceeded', 'cannotDownloadFile'), '' wenn unbekannt
    (etwa die HTML-Seite 'Sorry...' bei zu vielen automatischen Abrufen)."""
    try:
        body = json.loads(ex.read(20000) or b"{}")
        errs = (body.get("error") or {}).get("errors") or []
        return (errs[0].get("reason") if errs else "") or ""
    except Exception:  # noqa: BLE001
        return ""


def crawl_drive(db: WissenDB, src: dict, log_fn=print) -> dict:
    """Oeffentlichen Drive-Ordner rekursiv ueber die Drive API v3 lesen (API-Schluessel; die HTML-Downloadpfade sind
    laut robots.txt fuer automatischen Abruf gesperrt). Unveraenderte Dateien (modifiedTime) werden nicht neu geladen.
    Dateien bleiben bei Google - gespeichert wird nur der Text fuer die Suche, Downloads laufen ueber den Drive-Link."""
    from .oc import OCR_BACKGROUND_S, extract_document_file, ocr_final
    from .mwn import MAX_FILE, stream_to_tempfile
    ocr_deadline = time.monotonic() + DRIVE_OCR_TOTAL_S     # Texterkennung fuer Bild-PDFs: Gesamtbudget pro Lauf
    key = google_key()
    sid = src["id"]
    if not key:
        log_fn(f"{sid}: kein Google-API-Schluessel (sudo google-key-setzen) - uebersprungen")
        return {"source": sid, "pages": 0, "changed": 0, "errors": 0}
    started = time.time()
    db.run(sid, started=started, note="laeuft")

    def api(url: str, binary: bool = False, limit: int = 2 * 1024 * 1024):
        sep = "&" if "?" in url else "?"
        req = urllib.request.Request(f"{url}{sep}key={key}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
        if len(data) > limit:      # frueher stillschweigend abgeschnitten -> kaputtes PDF, kein Text
            raise ValueError(f"Antwort groesser als {limit // (1024 * 1024)} MB")
        time.sleep(1.5 if binary else 0.25)       # Downloads gemaechlich - Google bremst sonst
        return data if binary else json.loads(data)

    def download(file_id: str, name: str) -> str:
        """Datei gestreamt in eine temporaere Datei (Folien-PDFs sind oft > 25 MB). -> Pfad"""
        req = urllib.request.Request(f"{DRIVE_API}/{file_id}?alt=media&supportsAllDrives=true&key={key}",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as r:
            path = stream_to_tempfile(r, MAX_FILE, os.path.splitext(name)[1])
        time.sleep(1.5)
        return path

    def export_pdf(file_id: str) -> str:
        """Google-Dokument/-Praesentation als PDF (fuer Seitenansicht und Bilder; Export max. 10 MB). -> Pfad"""
        req = urllib.request.Request(f"{DRIVE_API}/{file_id}/export?mimeType=application%2Fpdf&key={key}",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as r:
            path = stream_to_tempfile(r, MAX_FILE, ".pdf")
        time.sleep(1.5)
        return path

    media_budget = DRIVE_MEDIA_PER_RUN if MEDIA is not None else 0

    def media_name(f: dict) -> str:
        """Dateiname im Zwischenspeicher ('' = nicht ablegen): Google-Dokumente/-Folien als PDF."""
        if f["mimeType"] in ("application/vnd.google-apps.document", "application/vnd.google-apps.presentation"):
            return f["name"] + ".pdf"
        from .medien import MEDIA_EXT
        return f["name"] if f["name"].lower().endswith(MEDIA_EXT) else ""

    def media_fetch(f: dict, url: str, title: str, text: str) -> None:
        """Datei nur fuer den Zwischenspeicher nachladen (Text ist schon im Index)."""
        nonlocal media_budget
        name = media_name(f)
        stamp = _iso_ts(f.get("modifiedTime") or "")
        if not name or media_budget <= 0 or int(f.get("size") or 0) > MAX_FILE or not media_missing(url, stamp):
            return
        media_budget -= 1
        try:
            tmp = polite(lambda: export_pdf(f["id"]) if name != f["name"] else download(f["id"], f["name"]))
        except Exception as ex:  # noqa: BLE001
            if getattr(ex, "stop_run", False):
                media_budget = 0
            log_fn(f"  Zwischenspeicher {title[:70]}: {type(ex).__name__} {getattr(ex, 'code', '') or ''}")
            return
        if not media_store(url, tmp, doc_url=url, scope="public", title=title, filename=name, stamp=stamp,
                           text=text):
            os.unlink(tmp)

    waited = 0.0

    def polite(fn):
        """Google-Bremse (403/429 wegen Abrufrate) respektieren: warten und es spaeter erneut versuchen, statt
        sofort aufzugeben (exponentielles Backoff wie von Google empfohlen; gleiche Verbindung, kein Umweg).
        Dateibezogene Sperren (z. B. Download vom Eigentuemer verboten) -> Fehler nur fuer diese Datei."""
        nonlocal waited
        wait = 60
        while True:
            try:
                return fn()
            except urllib.error.HTTPError as ex:
                if ex.code not in (403, 429):
                    raise
                reason = _google_reason(ex)
                ex.reason_text = reason
                if reason and reason not in _GOOGLE_RATE_REASONS:
                    raise
                if reason == "dailyLimitExceeded" or waited + wait > MAX_DRIVE_BACKOFF_S:
                    ex.stop_run = True
                    raise
                log_fn(f"{sid}: Google bremst (HTTP {ex.code} {reason or 'ohne Grund'}) - warte {wait}s")
                time.sleep(wait)
                waited += wait
                wait = min(wait * 2, 900)

    files, folders = [], [(src["folder_id"], [])]
    while folders and len(files) < src.get("max_files", 3000):
        fid, trail = folders.pop()
        page = ""
        while True:
            q = urllib.parse.quote(f"'{fid}' in parents and trashed=false")
            res = api(f"{DRIVE_API}?q={q}&pageSize=1000&supportsAllDrives=true&includeItemsFromAllDrives=true"
                      f"&fields=nextPageToken,files(id,name,mimeType,modifiedTime,size,webViewLink)"
                      + (f"&pageToken={page}" if page else ""))
            for f in res.get("files", []):
                if f["mimeType"] == "application/vnd.google-apps.folder":
                    folders.append((f["id"], trail + [f["name"]]))
                else:
                    files.append((f, trail))
            page = res.get("nextPageToken") or ""
            if not page:
                break
    changed = errors = 0
    throttled = 0          # Google bremst dauerhaft (Backoff ausgeschoepft) -> fuer diesen Lauf aufhoeren
    for f, trail in files:
        url = f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view"
        title = " › ".join(trail + [f["name"]])
        mod = f.get("modifiedTime") or ""
        old = db.get(url)
        if old and old["etag"] == mod and old["text"]:
            db.touch(url)
            if throttled < 3:
                media_fetch(f, url, title, old["text"])
            continue
        text, kind = "", "pdf"
        ocr_pending = False
        if throttled >= 3:      # nicht weiter anfragen; Platzhalter ohne etag -> naechster Lauf holt nach
            if not old:
                db.upsert(url=url, scope="public", source=sid, title=title, text=f"Datei im Studi-Drive: {title}",
                          kind=kind, etag="", lastmod=mod[:10])
            else:
                db.touch(url)
            continue
        try:
            mt = f["mimeType"]
            size = int(f.get("size") or 0)
            if mt in _EXPORT:
                data = polite(lambda: api(f"{DRIVE_API}/{f['id']}/export?mimeType={urllib.parse.quote(_EXPORT[mt])}",
                                          True, MAX_DOC_BYTES))
                text = extract_xlsx(data) if mt.endswith("spreadsheet") else data.decode("utf-8", "replace")
            elif size <= MAX_FILE and re.search(r"pdf|word|officedocument|opendocument|text/|presentation|sheet", mt):
                tmp = polite(lambda: download(f["id"], f["name"]))
                kept = False
                try:
                    if "sheet" in mt or f["name"].lower().endswith((".xlsx", ".xlsm")):
                        with open(tmp, "rb") as fh:
                            text = extract_xlsx(fh.read())
                    else:
                        budget = max(0.0, min(OCR_BACKGROUND_S, ocr_deadline - time.monotonic()))
                        text, _info = extract_document_file(f["name"], mt, tmp, budget)
                        if _info.get("ocr"):
                            log_fn(f"  Texterkennung {f['name'][:60]}: {_info['ocr']}")
                        if not ocr_final(_info, budget):
                            ocr_pending = True      # Budget aufgebraucht -> Text vorerst ohne OCR, spaeter nachholen
                finally:
                    if MEDIA is not None and media_name(f) == f["name"]:
                        kept = media_store(url, tmp, doc_url=url, scope="public", title=title, filename=f["name"],
                                           stamp=_iso_ts(mod), text=text or "")
                    if not kept:
                        os.unlink(tmp)
        except Exception as ex:  # noqa: BLE001
            errors += 1
            code = getattr(ex, "code", None)
            if getattr(ex, "stop_run", False):
                throttled = 3
                log_fn(f"{sid}: Google bremst den Abruf weiter (HTTP {code} {getattr(ex, 'reason_text', '')}) "
                       f"- Rest beim naechsten Lauf")
            log_fn(f"  Fehler bei {title[:80]}: {type(ex).__name__} {code or ''} {getattr(ex, 'reason_text', '')}")
            if old and old["etag"]:     # alte Fassung behalten, spaeter erneut versuchen
                db.touch(url)
                continue
            mod = ""                    # ohne etag -> wird beim naechsten Lauf erneut geladen
        if ocr_pending:
            mod = ""                    # Bild-PDF ohne (vollstaendige) Texterkennung -> naechster Lauf erneut
        # auch ohne Text auffindbar (Name + Ordnerpfad), z. B. Bilder/Videos
        body = (text or "").strip() or f"Datei im Studi-Drive: {title}"
        changed += db.upsert(url=url, scope="public", source=sid, title=title, text=body, kind=kind, etag=mod,
                             lastmod=(f.get("modifiedTime") or "")[:10])
        with db._lock:
            db.db.execute("UPDATE docs SET modified=? WHERE url=?", ((f.get("modifiedTime") or "")[:10] or None, url))
        if throttled < 3 and mod:
            media_fetch(f, url, title, body)
    removed = db.prune(sid, started - 60) if files else 0
    db.run(sid, finished=time.time(), pages=len(files), changed=changed, errors=errors,
           note=f"ok, {removed} entfernt")
    log_fn(f"{sid}: {len(files)} Dateien, {changed} neu/geaendert, {errors} Fehler, {removed} entfernt "
           f"({time.time() - started:.0f}s)")
    return {"source": sid, "pages": len(files), "changed": changed, "errors": errors}


def crawl_public(only: str | None = None) -> None:
    db = WissenDB()
    init_media()
    fetcher = PublicFetcher()
    for src in load_sources():
        if only and src["id"] != only:
            continue
        try:
            if src.get("type") == "gdrive":
                crawl_drive(db, src)
                continue
            crawl_source(db, src, fetcher)
        except Exception as ex:  # noqa: BLE001
            log.exception("Crawl %s fehlgeschlagen", src["id"])
            db.run(src["id"], finished=time.time(), note=f"Fehler: {type(ex).__name__}")



# --------------------------------------------------------------------------- Indexer hinter dem Login
OC_SEEDS = ["/de/node/183669", "/de/node/396765", "/de/node/321611", "/de/node/1170602", "/de/node/338310",
            "/de/node/338311", "/de/node/182344", "/de/m6-antrag"]
OC_FOLLOW = re.compile(r"^/(?:de/node/\d+|sites/default/(?:public|files)/[^?#]+\.pdf)$", re.I)


def index_oc(db: WissenDB, oc_service, ctx, *, max_docs: int = 300, chunk: int = 35,
             log_fn: Callable[[str], None] = log.info) -> dict:
    """OC-Infoseiten + PDFs (nicht Kurse/Buchungen) -> scope 'oc'. Laeuft in Haeppchen (Tunnel max. ~10 min)."""
    from .kalender import OC_BASE
    from .oc import extract_document
    started = time.time()
    db.run("oc-intern", started=started, note="laeuft")
    queue = deque(OC_SEEDS)
    seen = set(queue)
    stored = changed = 0
    while queue and stored < max_docs:
        batch = [queue.popleft() for _ in range(min(chunk, len(queue)))]

        def work(c, batch=batch):
            nonlocal stored, changed
            for path in batch:
                try:
                    if path.lower().endswith(".pdf"):
                        qpath = urllib.parse.quote(path, safe="/")   # Leerzeichen/Umlaute in Dateinamen
                        ctype, name, data = c.download(qpath, MAX_DOC_BYTES)
                        text, _ = extract_document(name or path.rsplit("/", 1)[-1], ctype, data)
                        media_store_bytes(OC_BASE + qpath, data, scope="oc", filename=name or path.rsplit("/", 1)[-1],
                                          title=urllib.parse.unquote(path.rsplit("/", 1)[-1]), text=text or "")
                        if text and len(text) > 40:
                            fname = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                            first = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) > 15), "")
                            changed += db.upsert(url=OC_BASE + qpath, scope="oc", source="oc-intern",
                                                 title=f"{first[:90]} ({fname})" if first else fname, text=text, kind="pdf")
                            stored += 1
                        continue
                    r = c.get(path)
                    if r.status != 200 or "node-oc-course" in r.text[:200000]:
                        continue  # Kursseiten (mit Buchen-Knopf) nicht aufnehmen
                    title, text, links = extract_html(OC_BASE + path, r.text)
                    if len(text) > 80:
                        changed += db.upsert(url=OC_BASE + path, scope="oc", source="oc-intern",
                                             title=title.replace(" | LMU", ""), text=text, kind="page")
                        stored += 1
                    for link in links:
                        p = urllib.parse.urlsplit(link)
                        if p.netloc and p.netloc != urllib.parse.urlsplit(OC_BASE).netloc:
                            continue
                        lp = urllib.parse.unquote(p.path) if p.path.lower().endswith(".pdf") else p.path
                        if OC_FOLLOW.match(lp) and lp not in seen and len(seen) < max_docs * 3:
                            seen.add(lp)
                            queue.append(lp)
                except Exception as ex:  # noqa: BLE001
                    log_fn(f"OC-Index {path}: {type(ex).__name__}")
                time.sleep(0.5)
        oc_service._run(ctx, work)
    removed = db.prune("oc-intern", started - 60) if not queue else 0
    db.run("oc-intern", finished=time.time(), pages=stored, changed=changed, errors=0,
           note=f"ok, {removed} veraltete entfernt")
    return {"stored": stored, "changed": changed}


def personal_data(text: str) -> bool:
    """Enthaelt der Text Daten anderer Studierender? (>= 5 verschiedene Matrikelnummern bzw. 7-9-stellige Nummern am
    Zeilenanfang, oder >= 10 verschiedene @campus-Adressen; wiederkehrende Kennungen in Fusszeilen zaehlen einmal)"""
    if not text:
        return False
    return (len(set(_MATRIKEL.findall(text))) >= 5 or len({m.strip() for m in _ROW_ID.findall(text)}) >= 5
            or len({m.lower() for m in _CAMPUS_MAIL.findall(text)}) >= 10)


def moodle_doc_scope(cid: int, text: str) -> str:
    return f"{PRIVATE_PREFIX}{cid}" if personal_data(text) else f"moodle:{cid}"


def reclassify_moodle_private(db: WissenDB) -> int:
    """Bestehende Moodle-Dokumente nach personal_data() auf moodle:/moodle-privat: verteilen. -> Anzahl Aenderungen"""
    with db._lock:
        rows = db.db.execute("SELECT id, scope, text FROM docs WHERE scope GLOB 'moodle:*' "
                             "OR scope GLOB 'moodle-privat:*'").fetchall()
    moves = []
    for r in rows:
        cid = int(r["scope"].split(":", 1)[1])
        want = moodle_doc_scope(cid, r["text"] or "")
        if want != r["scope"]:
            moves.append((want, r["id"]))
    if moves:
        with db._lock:
            db.db.executemany("UPDATE docs SET scope=? WHERE id=?", moves)
        db._moodle_scopes = None
    return len(moves)


_TEXTLESS = (".ppt", ".pps", ".pot", ".ppsx", ".potx", ".odp", ".doc", ".rtf")   # Text erst nach Umwandlung


def _indexable_file(f: dict) -> bool:
    return (f.get("filename") or "").lower().endswith((".pdf", ".docx", ".pptx", ".odt", ".txt") + _TEXTLESS)


def init_media() -> None:
    """Datei-Zwischenspeicher fuer Prozesse ausserhalb der App (Crawler) einrichten, wenn eingeschaltet."""
    global MEDIA, MEDIA_MAX_BYTES
    if MEDIA is not None:
        return
    try:
        from .config import load_config
        from .medien import MedienDB
        cfg = load_config()
        if cfg.enable_media:
            MEDIA = MedienDB(cfg.media_db_path, cfg.media_cache_dir, cfg.media_images_dir)
            MEDIA_MAX_BYTES = int(cfg.media_cache_max_gb * 10**9)
    except Exception as ex:  # noqa: BLE001
        log.warning("Datei-Zwischenspeicher nicht verfuegbar: %s", str(ex)[:120])


def media_store(url: str, tmp: str, *, doc_url: str, scope: str, title: str, filename: str, stamp: int,
                text: str = "") -> bool:
    """Geladene Datei (Moodle, Studi-Drive, OC) in den Zwischenspeicher verschieben statt loeschen - fuer Seiten-
    ansicht, Bilder und Bildtexte. Dateien mit Daten anderer Studierender ausserhalb von Moodle (dort gibt es den
    Bereich moodle-privat) werden nicht abgelegt. -> verschoben? (False: Aufrufer loescht tmp)"""
    from .medien import MEDIA_EXT
    if MEDIA is None or not filename.lower().endswith(MEDIA_EXT):
        return False
    if not scope.startswith(("moodle:", PRIVATE_PREFIX)) and personal_data(text or ""):
        return False
    try:
        return MEDIA.put(url, tmp, doc_url=doc_url, scope=scope, title=title, filename=filename,
                         timemodified=int(stamp or 0), max_bytes=MEDIA_MAX_BYTES)
    except Exception as ex:  # noqa: BLE001 - Zwischenspeicher ist Beiwerk
        log.warning("Datei-Zwischenspeicher: %s", str(ex)[:120])
        return False


def media_store_bytes(url: str, data: bytes, *, scope: str, filename: str, title: str, text: str = "",
                      doc_url: str | None = None) -> bool:
    """Wie media_store fuer Dateien, die schon im Speicher liegen (OC); Stand = Pruefsumme, unveraenderte Dateien
    werden nicht neu geschrieben."""
    import tempfile
    import zlib
    from .medien import MEDIA_EXT
    if MEDIA is None or not data or not filename.lower().endswith(MEDIA_EXT):
        return False
    stamp = zlib.crc32(data)
    if not media_missing(url, stamp):
        return True
    fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(filename)[1], dir=str(MEDIA.cache_dir.parent))
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    if media_store(url, tmp, doc_url=doc_url or url, scope=scope, title=title, filename=filename, stamp=stamp,
                   text=text):
        return True
    os.unlink(tmp)
    return False


def media_missing(url: str, stamp: int) -> bool:
    """Datei sollte (noch) in den Zwischenspeicher?"""
    return MEDIA is not None and not MEDIA.is_cached(url, int(stamp or 0))


def _iso_ts(s: str) -> int:
    try:
        return int(dt.datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def _cache_put(f: dict, tmp: str, cache: dict | None, text: str) -> bool:
    """Geladene Moodle-Datei in den Zwischenspeicher verschieben (statt loeschen). -> verschoben?"""
    if not cache:
        return False
    return media_store(f.get("fileurl") or "", tmp, doc_url=cache["doc_url"],
                       scope=moodle_doc_scope(cache["cid"], text or ""), title=cache["title"],
                       filename=f.get("filename") or "", stamp=int(f.get("timemodified") or 0), text=text)


def _cache_missing(moodle, ctx, files: list[dict], max_file_mb: int, cache: dict, budget: int,
                   force: bool = False) -> int:
    """Noch nicht zwischengespeicherte Dateien nachladen (ohne Text neu zu erkennen). -> Anzahl Downloads"""
    from .medien import MEDIA_EXT
    if MEDIA is None:
        return 0
    n = 0
    for f in files:
        if (n >= budget and not force) or not (f.get("filename") or "").lower().endswith(MEDIA_EXT):
            continue
        if (f.get("filesize") or 0) > max_file_mb * 1024 * 1024 or \
                MEDIA.is_cached(f.get("fileurl") or "", int(f.get("timemodified") or 0)):
            continue
        try:
            name, ctype, tmp = moodle.download_to_file(ctx, f["fileurl"], max_file_mb * 1024 * 1024)
        except Exception as ex:  # noqa: BLE001
            log.warning("Moodle-Datei %s nicht ladbar: %s", (f.get("filename") or "")[:60], str(ex)[:80])
            continue
        n += 1
        if not _cache_put(f, tmp, cache, cache.get("text") or ""):
            os.unlink(tmp)
        time.sleep(0.3)
    return n


def _moodle_file_text(moodle, ctx, f: dict, max_file_mb: int, ocr_s: float = 0,
                      cache: dict | None = None) -> tuple[str | None, bool]:
    """Moodle-Datei gestreamt laden und nur den Text behalten; Bild-PDFs bekommen bis zu ocr_s Sekunden
    Texterkennung. -> (Text oder None bei Fehler, endgueltig?). Nicht endgueltig = OCR nur teilweise/ausgelassen,
    naechster Lauf versucht es erneut. cache: Datei danach in den Zwischenspeicher (Seitenansicht/Bilder).
    Alte Office-Formate (.ppt/.pps/.doc ...) liefern hier keinen Text - den gewinnt der Hintergrund-Dienst nach
    der Umwandlung (Eintrag '<datei>#medien')."""
    from .oc import extract_document_file, ocr_final
    try:
        name, ctype, tmp = moodle.download_to_file(ctx, f["fileurl"], max_file_mb * 1024 * 1024)
    except Exception as ex:  # noqa: BLE001
        log.warning("Moodle-Datei %s nicht ladbar: %s", (f.get("filename") or "")[:60], str(ex)[:80])
        return None, False
    if (f.get("filename") or "").lower().endswith(_TEXTLESS):
        if not _cache_put(f, tmp, cache, ""):
            os.unlink(tmp)
        return "", True
    text, info = None, {}
    try:
        text, info = extract_document_file(name, ctype, tmp, ocr_s)
    finally:
        if not _cache_put(f, tmp, cache, text or ""):
            os.unlink(tmp)
    if text is None:
        log.warning("Moodle-Datei %s: %s", (f.get("filename") or "")[:60], info.get("extract_error"))
    if info.get("ocr"):
        log.info("Moodle-Datei %s: Texterkennung %s", (f.get("filename") or "")[:60], info["ocr"])
    return text, ocr_final(info, ocr_s)


def index_moodle_course(db: WissenDB, moodle, ctx, course: dict, *, max_files: int = 150,
                        max_file_mb: int = 150, prune: bool = True, fetch_url: str = "",
                        ocr_s: float | None = None, ocr_total_s: float = 30 * 60) -> dict:
    """Ein Med.Moodle-Kurs -> scope 'moodle:<id>' (Struktur, Seiten, Ankuendigungen, Dateien als Text).
    Datei-Ressourcen bekommen den Dateitext in ihren eigenen Eintrag; max_files begrenzt die Downloads pro Lauf
    (fetch_url: diese eine Ressource auf jeden Fall laden - Live-Abruf ueber lmu_wissen_seite).
    Bild-PDFs: Texterkennung bis ocr_s Sekunden pro Datei, hoechstens ocr_total_s pro Lauf."""
    from .oc import OCR_BACKGROUND_S, extract_document
    ocr_s = OCR_BACKGROUND_S if ocr_s is None else ocr_s
    ocr_deadline = time.monotonic() + ocr_total_s

    def file_text(f: dict, cache: dict | None = None) -> tuple[str | None, bool]:
        left = ocr_deadline - time.monotonic()
        return _moodle_file_text(moodle, ctx, f, max_file_mb, max(0.0, min(ocr_s, left)), cache)

    cid, cname = course["course_id"], course["name"] or f"Kurs {course['course_id']}"
    sid = f"moodle:{cid}"
    started = time.time()
    db.run(sid, started=started, note="laeuft")
    base = moodle.base
    changed = files = 0
    secs = moodle.call(ctx, "core_course_get_contents", courseid=cid)
    from .moodle import _clean_html
    try:   # offen = Gastzugang oder Selbsteinschreibung ohne Schluessel -> fuer alle mit Moodle-Zugang sichtbar
        methods = moodle.call(ctx, "core_enrol_get_course_enrolment_methods", courseid=cid)
        on = [m for m in methods if m.get("status") in (True, 1, "1", "true")]
        how = "zuteilung"
        if any(m.get("type") == "guest" for m in on):
            how = "gast"
        else:
            for m in on:
                if m.get("type") == "self":
                    info = moodle.call(ctx, "enrol_self_get_instance_info", instanceid=m["id"])
                    how = "selbst-mit-schluessel" if info.get("enrolpassword") else "selbst"
                    if how == "selbst":
                        break
        db.set_course(cid, cname, how in ("gast", "selbst"), how)
    except Exception:
        log.warning("Einschreibe-Methoden fuer Kurs %s nicht lesbar", cid)
    for s in secs:
        sname = s.get("name") or f"Abschnitt {s.get('section')}"
        if s.get("summary"):
            stext = _clean_html(s["summary"], 20000)
            changed += db.upsert(url=f"{base}/course/view.php?id={cid}#section-{s.get('section')}",
                                 scope=moodle_doc_scope(cid, stext), source=sid, title=f"{cname} › {sname}",
                                 text=stext, kind="moodle")
        for m in s.get("modules", []):
            if not m.get("uservisible", True):
                continue
            mtitle = f"{cname} › {sname} › {m.get('name')}"
            parts = [f"Typ: {m.get('modname')}"]
            if m.get("description"):
                parts.append(_clean_html(m["description"], 20000))
            fl = [f for f in m.get("contents", []) or [] if f.get("type") == "file"]
            if fl:
                parts.append("Dateien: " + ", ".join(f.get("filename", "") for f in fl[:60]))
            url = m.get("url") or f"{base}/mod/{m.get('modname')}/view.php?id={m['id']}"
            # Seiten (mod_page): Inhalt steckt in index.html
            if m.get("modname") == "page":
                idx = next((f for f in fl if f.get("filename") == "index.html"), None)
                old = db.get(url)
                if idx and old and old["lastmod"] == str(idx.get("timemodified")):
                    db.touch(url)
                    continue
                if idx:
                    try:
                        name, ctype, data = moodle.download_raw(ctx, idx["fileurl"], 5 * 1024 * 1024)
                        text, _ = extract_document("index.html", "text/html", data)
                        parts.append(text or "")
                    except Exception:
                        pass
            # Interaktive Lektionen (H5P): Inhalt nur auf ausdruecklichen Aufruf laden (siehe h5p.py)
            if m.get("modname") == "hvp":
                if _h5p_doc(db, moodle, ctx, cid, sid, url, mtitle, parts, force=url == fetch_url):
                    changed += 1
                continue
            pidx = next((f for f in fl if f.get("filename") == "index.html"), None) if m.get("modname") == "page" else None
            lastmod = str(pidx.get("timemodified")) if pidx else ""
            # Datei-Ressourcen: Text der Datei(en) im Eintrag selbst speichern - so liefern Suche und
            # lmu_wissen_seite fuer mod/resource/view.php den Volltext statt nur "Typ: resource, Dateien: ...".
            tfiles = [f for f in fl if _indexable_file(f)] if m.get("modname") == "resource" else []
            if tfiles:
                stamp = "dateien:" + ",".join(str(f.get("timemodified") or 0) for f in tfiles)
                old = db.get(url)
                cinfo = {"cid": cid, "doc_url": url, "title": mtitle, "text": old["text"] if old else ""}
                if old and old["lastmod"] == stamp and old["text"]:
                    db.touch(url)
                    # Moodle fuer alle: Dateien zwischenspeichern (Seitenansicht, Bilder, Download ohne Einschreibung)
                    files += _cache_missing(moodle, ctx, tfiles, max_file_mb, cinfo, max_files - files,
                                            force=url == fetch_url)
                    continue
                contents, complete = [], True
                for f in tfiles:
                    furl = (f.get("fileurl") or "").split("?")[0]
                    prev = db.get(furl)        # frueherer Einzeleintrag der Datei: als Zwischenspeicher nutzen
                    text = prev["text"] if prev and prev["lastmod"] == str(f.get("timemodified")) else None
                    final = True
                    if text is None and (f.get("filesize") or 0) <= max_file_mb * 1024 * 1024 and \
                            (files < max_files or url == fetch_url):
                        text, final = file_text(f, cinfo)
                        files += 1
                        time.sleep(0.3)
                    if text is None or not final:
                        complete = False
                        if prev:
                            db.touch(furl)     # alte Fassung nicht wegraeumen, solange der neue Text fehlt
                    if text and text.strip():
                        contents.append(f"Inhalt der Datei {f.get('filename')}:\n{text}")
                files += _cache_missing(moodle, ctx, tfiles, max_file_mb, cinfo, max_files - files,
                                        force=url == fetch_url)
                if not complete and old and len(old["text"] or "") > len("\n\n".join(parts + contents)) + 40:
                    db.touch(url)              # bisherigen (volleren) Text behalten, naechster Lauf versucht es erneut
                    continue
                parts += contents
                lastmod = stamp if complete else ""
            mtext = "\n\n".join(parts)
            changed += db.upsert(url=url, scope=moodle_doc_scope(cid, mtext), source=sid, title=mtitle, text=mtext,
                                 kind="moodle", lastmod=lastmod)
            ts = max([f.get("timemodified") or 0 for f in fl] + [0])
            if ts:
                with db._lock:
                    db.db.execute("UPDATE docs SET modified=? WHERE url=?",
                                  (time.strftime("%Y-%m-%d", time.localtime(ts)), url))
            if m.get("modname") == "folder":
                for f in fl:
                    if files >= max_files:
                        break
                    if not _indexable_file(f) or (f.get("filesize") or 0) > max_file_mb * 1024 * 1024:
                        continue
                    furl = (f.get("fileurl") or "").split("?")[0]
                    old = db.get(furl)
                    fcache = {"cid": cid, "doc_url": furl, "title": f"{mtitle} › {f.get('filename')}",
                              "text": old["text"] if old else ""}
                    if old and old["lastmod"] == str(f.get("timemodified")):
                        db.touch(furl)
                        files += _cache_missing(moodle, ctx, [f], max_file_mb, fcache, max_files - files)
                        continue
                    text, final = file_text(f, fcache)
                    if text is None:
                        continue
                    files += 1
                    if not text and (f.get("filename") or "").lower().endswith(_TEXTLESS):
                        text = (f"Datei {f.get('filename')} (Praesentation/Dokument im Altformat - Text und Bilder "
                                "stehen im Eintrag 'Seiten/Bilder' derselben Datei)")
                    if text and len(text) > 40:
                        changed += db.upsert(url=furl, scope=moodle_doc_scope(cid, text), source=sid,
                                             title=f"{mtitle} › {f.get('filename')}",
                                             text=text, kind="pdf",
                                             lastmod=str(f.get("timemodified")) if final else "")
                        with db._lock:
                            db.db.execute("UPDATE docs SET modified=? WHERE url=?", (time.strftime(
                                "%Y-%m-%d", time.localtime(f.get("timemodified") or time.time())), furl))
                    time.sleep(0.3)
    # Ankuendigungen / Foren
    try:
        for fo in moodle.call(ctx, "mod_forum_get_forums_by_courses", courseids=[cid])[:5]:
            d = moodle.call(ctx, "mod_forum_get_forum_discussions", forumid=fo["id"], sortorder=1, page=0, perpage=50)
            for x in d.get("discussions", []):
                durl = f"{base}/mod/forum/discuss.php?d={x.get('discussion')}"
                ftext = _clean_html(x.get("message"), 20000)
                changed += db.upsert(url=durl, scope=moodle_doc_scope(cid, ftext),
                                     source=sid, title=f"{cname} › {fo.get('name')} › {x.get('subject') or x.get('name')}",
                                     text=ftext, kind="forum")
                ts = x.get("timemodified") or x.get("modified") or x.get("created")
                if ts:   # Datum der Ankuendigung -> Aktualitaet in der Rangfolge + Anzeige
                    with db._lock:
                        db.db.execute("UPDATE docs SET modified=? WHERE url=?",
                                      (time.strftime("%Y-%m-%d", time.localtime(ts)), durl))
    except Exception:
        pass
    removed = db.prune(sid, started - 60) if prune else 0
    if prune:
        db.run(sid, finished=time.time(), pages=files, changed=changed, errors=0, note=f"{cname[:80]} | {removed} entfernt")
    return {"course_id": cid, "changed": changed, "files": files}


def _h5p_doc(db: WissenDB, moodle, ctx, cid: int, sid: str, url: str, title: str, parts: list[str], *,
             force: bool) -> bool:
    """Eintrag einer H5P-Lektion; geladener Inhalt bleibt bei normalen Indexlaeufen erhalten. -> geaendert?"""
    from . import h5p
    old = db.get(url)
    if old and (old["lastmod"] or "").startswith(h5p.STAMP):
        age = time.time() - float(old["lastmod"][len(h5p.STAMP):] or 0)
        if not force or age < h5p.MAX_AGE_S:
            db.touch(url)
            return False
    web = getattr(moodle, "web", None)
    if not force or web is None:
        return db.upsert(url=url, scope=moodle_doc_scope(cid, "\n\n".join(parts)), source=sid, title=title, kind="moodle",
                         text="\n\n".join(parts + ["Interaktive Lektion (H5P): Der Inhalt wird beim Oeffnen mit "
                                                   "lmu_wissen_seite(url) geladen."]))
    try:
        d = h5p.fetch(web, ctx, url)
    except h5p.H5PError as ex:
        log.warning("H5P-Lektion %s: %s", url[-40:], ex)
        if old and (old["lastmod"] or "").startswith(h5p.STAMP):
            db.touch(url)
            return False
        return db.upsert(url=url, scope=moodle_doc_scope(cid, "\n\n".join(parts)), source=sid, title=title, kind="moodle",
                         text="\n\n".join(parts + [f"Interaktive Lektion (H5P), Inhalt gerade nicht ladbar: {ex}"]))
    body = [*parts, f"Interaktive Lektion ({d['library'] or 'H5P'}): {d['title']}".rstrip(": ")]
    if d["videos"]:
        body.append("Videos/Ton in der Lektion:\n" + "\n".join(d["videos"]))
    body.append(d["text"])
    text = "\n\n".join(b for b in body if b)
    scope = moodle_doc_scope(cid, text)
    changed = db.upsert(url=url, scope=scope, source=sid, title=title, text=text, kind="moodle",
                        lastmod=f"{h5p.STAMP}{time.time():.0f}")
    if MEDIA is not None and any(d["images"]):
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(MEDIA.cache_dir.parent))
        os.close(fd)
        os.unlink(tmp)
        try:
            h5p.images_pdf(d["images"], tmp)
            name = re.sub(r"[^\w .-]+", " ", title.rsplit(" › ", 1)[-1]).strip()[:80] or "Lektion"
            if not media_store(url, tmp, doc_url=url, scope=scope, title=title, filename=f"{name} (Bilder).pdf",
                               stamp=int(time.time()), text=text) and os.path.exists(tmp):
                os.unlink(tmp)
        except Exception:  # noqa: BLE001 - Bilder sind Beiwerk
            log.exception("H5P-Bilder %s nicht ablegbar", url[-40:])
            if os.path.exists(tmp):
                os.unlink(tmp)
    return changed


def course_stale(db: WissenDB, cid: int, max_age_s: float) -> bool:
    r = db.runs().get(f"moodle:{cid}")
    return not r or not r.get("finished") or time.time() - r["finished"] > max_age_s


# --------------------------------------------------------------------------- Live-Pruefung (Aktualitaet)
def _doc_date(kind: str, data: bytes, hdr: dict) -> str:
    """Bestes verfuegbares Aenderungsdatum (YYYY-MM-DD): PDF-Metadaten, sonst HTTP Last-Modified."""
    if kind == "pdf":
        m = re.search(rb"/ModDate\s*\(D:(\d{8})", data[:200000]) or re.search(rb"/CreationDate\s*\(D:(\d{8})", data[:200000])
        if m:
            d = m.group(1).decode()
            return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    lm = hdr.get("Last-Modified", "")
    if lm:
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(lm).strftime("%Y-%m-%d")
        except Exception:
            pass
    return ""


def live_refresh_public(db: WissenDB, url: str, timeout: float = 8.0) -> dict:
    """Oeffentliche Seite/PDF jetzt bei der Quelle pruefen; Index aktualisieren.
    -> {"status": "unchanged"|"updated"|"gone"|"unreachable", "row": aktueller Datensatz oder None}"""
    row = db.get(url)
    if not row or row["scope"] != "public":
        return {"status": "unreachable", "row": row}
    if drive_file_id(url):      # Studi-Drive: Stand des naechtlichen API-Abgleichs (kein HTML-Abruf)
        return {"status": "unchanged", "row": row}
    hdr = {"User-Agent": UA, "Accept-Language": "de,en;q=0.5"}
    if row["etag"]:
        hdr["If-None-Match"] = row["etag"]
    if row["lastmod"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["lastmod"] or ""):
        hdr["If-Modified-Since"] = row["lastmod"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=timeout) as r:
            data = r.read(MAX_DOC_BYTES + 1)
            ctype, rh = r.headers.get_content_type() or "", dict(r.headers)
    except urllib.error.HTTPError as ex:
        if ex.code == 304:
            db.touch(url)
            return {"status": "unchanged", "row": db.get(url)}
        if ex.code in (404, 410):
            with db._lock:
                db.db.execute("DELETE FROM docs WHERE url=?", (url,))
            return {"status": "gone", "row": None}
        return {"status": "unreachable", "row": row}
    except Exception:
        return {"status": "unreachable", "row": row}
    try:
        if ctype == "application/pdf" or data[:5] == b"%PDF-":
            title, text = extract_pdf(data)
            title = row["title"] if not title or len(title) < 6 else title
            kind = "pdf"
        else:
            title, text, _ = extract_html(url, decode_html(data, rh.get("Content-Type", "")))
            kind = "page"
    except Exception:
        return {"status": "unreachable", "row": row}
    changed = db.upsert(url=url, scope="public", source=row["source"], title=title, text=text, kind=kind,
                        etag=rh.get("ETag", ""), lastmod=rh.get("Last-Modified", ""))
    with db._lock:
        db.db.execute("UPDATE docs SET modified=? WHERE url=?", (_doc_date(kind, data, rh), url))
    return {"status": "updated" if changed else "unchanged", "row": db.get(url)}


# --------------------------------------------------------------------------- Altfragen-Import (eigener Export)
_Q_START = re.compile(r"^(\d{1,5})\.\s+(.*)$")
_OPT = re.compile(r"^([A-H])\)\s+(.*)$")
_TOPIC = re.compile(r"^(?!\d+\.\s)(.{2,120}?)\s+\((\d+)\)$")
_DATE = re.compile(r"\[(\d{4}-\d{2}-\d{2})\s*([^\]]*)\]\s*$")


def parse_altfragen_pdf(path: str) -> tuple[str, list[dict]]:
    """Export-PDF ('<Fach> – Altfragen (docsdocs)') -> (Fach, [Fragen])."""
    from pypdf import PdfReader
    lines: list[str] = []
    for p in PdfReader(path).pages:
        lines += [ln.rstrip() for ln in (p.extract_text() or "").splitlines()]
    head = lines[0] if lines else ""
    if lines and "Altfragen" not in head and len(lines) > 1:   # Titel bricht in eine zweite Zeile um
        head = head + " " + lines[1]
        lines = [head] + lines[2:]
    subject = re.sub(r"\s*[–-]\s*Altfragen.*$", "", head).strip() or Path(path).stem
    qs: list[dict] = []
    topic, cur, field = "", None, None

    def flush():
        if cur:
            qs.append(cur)
    for ln in lines[1:]:
        s = ln.strip()
        if not s or s.startswith("Stand ") and "Fragen" in s or s.startswith("ungeprüft"):
            continue
        m_t = _TOPIC.match(s)
        m_q = _Q_START.match(s)
        if m_t and not _OPT.match(s) and (cur is None or field in ("comment", "opt")) and not m_q:
            flush()
            cur, field, topic = None, None, m_t.group(1).strip()
            continue
        if m_q and (cur is None or field in ("opt", "comment")):
            flush()
            cur = {"subject": subject, "topic": topic, "nr": int(m_q.group(1)), "question": m_q.group(2),
                   "options": [], "comments": [], "date": "", "semester": ""}
            field = "q"
            continue
        if cur is None:
            continue
        m_o = _OPT.match(s)
        if m_o and field in ("q", "opt"):
            cur["options"].append([m_o.group(1), m_o.group(2)])
            field = "opt"
        elif s.startswith("Kommentar:"):
            cur["comments"].append(s[len("Kommentar:"):].strip())
            field = "comment"
        elif field == "q":
            cur["question"] += " " + s
        elif field == "opt":
            cur["options"][-1][1] += " " + s
        elif field == "comment":
            cur["comments"][-1] += " " + s
    flush()
    for q in qs:
        m = _DATE.search(q["question"])
        if m:
            q["date"], q["semester"] = m.group(1), m.group(2).strip()
            q["question"] = q["question"][:m.start()].strip()
        q["question"] = re.sub(r"\s*\(Bitte kreuzen Sie (?:eine|zwei|die richtige) Antworte?n? an!?\)\s*", " ", q["question"]).strip()
        q["correct"] = [o[0] for o in q["options"] if "✔" in o[1]]
        for o in q["options"]:
            o[1] = o[1].replace("✔", "").strip()
    return subject, qs


def altfrage_text(q: dict) -> str:
    opts = "\n".join(f"{k}) {v}" + ("   <- richtig" if k in q["correct"] else "") for k, v in q["options"])
    parts = [q["question"], opts, f"Richtige Antwort: {', '.join(q['correct']) or 'nicht markiert'}"]
    if q["comments"]:
        parts.append("Kommentare (Nutzer, ungeprueft):\n- " + "\n- ".join(q["comments"]))
    return "\n\n".join(parts)


def import_altfragen(db: WissenDB, pdf_dir: str, owner_email: str, log_fn=print) -> dict:
    """Altfragen-Export einer Person -> scope 'altfragen:<email>' (nur sie und ausdruecklich Freigegebene)."""
    scope = f"altfragen:{owner_email.lower()}"
    started = time.time()
    total, per_subject = 0, {}
    for pdf in sorted(Path(pdf_dir).rglob("*.pdf")):
        subject, qs = parse_altfragen_pdf(str(pdf))
        per_subject[subject] = len(qs)
        slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")
        for i, q in enumerate(qs, 1):   # Nummern beginnen pro Thema neu -> laufende Nummer als Schluessel
            url = f"altfragen://{owner_email.lower()}/{slug}/{i:05d}"
            title = f"{subject} › {q['topic']} › Frage {q['nr']}" + (f" ({q['date']} {q['semester']})" if q["date"] else "")
            db.upsert(url=url, scope=scope, source=scope, title=title, text=altfrage_text(q), kind="altfrage",
                      lastmod=json.dumps({"subject": subject, "topic": q["topic"], "date": q["date"],
                                          "semester": q["semester"], "correct": q["correct"]}, ensure_ascii=False))
            with db._lock:
                db.db.execute("UPDATE docs SET modified=? WHERE url=?", (q["date"] or None, url))
            total += 1
        log_fn(f"  {subject}: {len(qs)} Fragen")
    removed = db.prune(scope, started - 60)
    db.run(scope, started=started, finished=time.time(), pages=total, changed=total, errors=0,
           note=f"Import {len(per_subject)} Faecher, {removed} alte entfernt")
    return {"questions": total, "subjects": per_subject}

if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) >= 2 and sys.argv[1] == "crawl":
        crawl_public(sys.argv[2] if len(sys.argv) > 2 else None)
    elif len(sys.argv) >= 3 and sys.argv[1] == "search":
        for h in WissenDB(readonly=True).search(" ".join(sys.argv[2:]), ["public", "oc"], limit=8):
            print(f"{h['score']:.2f} [{h['source']}] {h['title'][:80]}\n     {h['url']}\n     {h['snip'][:200]}")
    else:
        print("Aufruf: python -m lmu_mail_mcp.wissen crawl [quelle] | search WOERTER")
