"""Persoenlicher Ueberblick "Fuer dich gerade wichtig": Studienabschnitt erkennen, kommende Termine, Fristen, Neues.

Grundsatz: nur wirklich Aktuelles. Fristen werden bei jedem Aufruf aus der aktuellen Fassung der offiziellen Quelle
gelesen (Wissensbasis, taeglich aufgefrischt) und nur gezeigt, wenn das Datum in der Zukunft liegt. Steht auf der
Seite kein kommender Termin mehr, verschwindet der Eintrag - es wird nichts aus frueheren Jahren hochgerechnet.
Kuratiert (deploy/abschnitte.json) sind nur: welche Fristen je Abschnitt wichtig sind und wo sie stehen, plus Links.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from pathlib import Path

from . import aktualitaet as akt
from . import ranking
from .wissen import query_groups

log = logging.getLogger("lmu_mail_mcp.ueberblick")
CONFIG = Path(__file__).resolve().parent.parent / "deploy" / "abschnitte.json"
_cfg_cache: dict = {"mtime": 0.0, "data": None}

ORDER = ["erstsemester", "vorklinik", "modul1", "modul23", "modul4", "modul5", "modul6", "pj"]


def config() -> dict:
    try:
        m = CONFIG.stat().st_mtime
    except OSError:
        return {"allgemein": {"fristen": [], "links": []}, "abschnitte": {}}
    if m != _cfg_cache["mtime"]:
        _cfg_cache["data"] = json.loads(CONFIG.read_text(encoding="utf-8"))
        _cfg_cache["mtime"] = m
    return _cfg_cache["data"]


def stages() -> list[dict]:
    ab = config().get("abschnitte", {})
    return [{"key": k, "label": ab[k]["label"]} for k in ORDER if k in ab]


# ---------------------------------------------------------------- Abschnitt erkennen
_MODUL = re.compile(r"\bModul\s*(2\s*/\s*3|2\s*\+\s*3|23|[1-6])\b|\bM\s?(23|4|5|6)\b(?![.,]\d)", re.I)
_CODE = re.compile(r"\b7M1([1-6])\d\d\b")
_VORKLINIK = re.compile(r"Anatomie|Biochemie|Physiologie|Histologie|Pr[äa]parierkurs|Terminologie|Physikum|Vorklinik|"
                        r"Chemie f[üu]r Medizin|Physik f[üu]r Medizin|Biologie f[üu]r Medizin|"
                        r"Medizinische Psychologie|Medizinische Soziologie", re.I)
_ERSTI = re.compile(r"Erstsemester|Ersti|Einf[üu]hrungswoche|1\. Fachsemester", re.I)
_PJ = re.compile(r"\bPJ\b|Praktisches Jahr|Tertial", re.I)


def _modul_key(m: re.Match) -> str:
    v = re.sub(r"\D", "", m.group(1) or m.group(2) or "")
    return "modul23" if v in ("2", "3", "23") else f"modul{v}"


def detect_stage(events: list[dict], courses: list[dict], today: dt.date) -> dict:
    """events: Stundenplan-Termine (to_dict) rund um heute; courses: Moodle-Kurse mit last_access."""
    score: dict[str, float] = {}
    why: dict[str, list[str]] = {}

    def vote(key: str, w: float, reason: str):
        score[key] = score.get(key, 0) + w
        if reason not in why.setdefault(key, []):
            why[key].append(reason)

    lo, hi = today - dt.timedelta(days=21), today + dt.timedelta(days=35)
    n_ev = 0
    for e in events:
        try:
            d = dt.date.fromisoformat(str(e.get("date"))[:10])
        except ValueError:
            continue
        if not lo <= d <= hi:
            continue
        n_ev += 1
        t = e.get("title") or ""
        m = _MODUL.search(t)
        c = _CODE.search(t)
        if m:
            vote(_modul_key(m), 1.0, "Stundenplan")
        elif c:
            vote("modul23" if c.group(1) in "23" else f"modul{c.group(1)}", 0.6, "Stundenplan")
        if _PJ.search(t):
            vote("pj", 1.0, "Stundenplan")
        if _VORKLINIK.search(t):
            vote("vorklinik", 0.8, "Stundenplan")
        if _ERSTI.search(t):
            vote("erstsemester", 1.5, "Stundenplan")
    recent = today - dt.timedelta(days=45)
    for c in courses:
        la = c.get("last_access")
        try:
            d = dt.date.fromisoformat(str(la)[:10]) if la else None
        except ValueError:
            d = None
        if not d or d < recent:
            continue
        name = re.sub(r"&amp;", "&", c.get("name") or "")
        m = _MODUL.search(name) or _MODUL.search(c.get("shortname") or "")
        if m:
            vote(_modul_key(m), 2.0, "Moodle-Kurse")
        elif _VORKLINIK.search(name):
            vote("vorklinik", 1.5, "Moodle-Kurse")
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    if not ranked or ranked[0][1] < 3:
        return {"stage": None, "confidence": None, "evidence": []}
    top, s1 = ranked[0]
    s2 = ranked[1][1] if len(ranked) > 1 else 0
    if s1 < 1.5 * s2:
        return {"stage": None, "confidence": None, "evidence": [], "candidates": [k for k, _ in ranked[:2]]}
    if top == "vorklinik" and score.get("erstsemester", 0) >= 3:
        top = "erstsemester"
    return {"stage": top, "confidence": "hoch" if s1 >= 6 and s1 >= 2.5 * s2 else "mittel",
            "evidence": why.get(top, [])}


# ---------------------------------------------------------------- Fristen aus aktuellen Quellen
def _unglue(text: str) -> str:
    """Zusammengeklebte Tabellenzellen trennen ("Sommersemester 202712. April 2027") und "April.2026" glätten."""
    text = re.sub(r"((?:19|20)\d\d)(?=\d{1,2}\.\s?(?:[A-Za-zÄÖÜ]|\d))", r"\1 | ", text)
    return re.sub(r"([a-zä])\.(20\d\d)\b", r"\1 \2", text)


def vorlesungszeiten(db, today: dt.date, horizon: int = 200) -> list[dict]:
    """Naechster Vorlesungsbeginn / letzter Vorlesungstag aus der offiziellen Tabelle der LMU."""
    with db._lock:
        r = db.db.execute("SELECT url, title, text FROM docs WHERE scope='public' AND url LIKE "
                          "'%1x1-des-studiums/vorlesungszeiten%' ORDER BY length(url) LIMIT 1").fetchone()
    if not r:
        return []
    text = _unglue(r["text"] or "")
    out = []
    for m in re.finditer(r"(Sommer|Winter)semester\s*(20\d\d(?:/\d\d)?)([^\n]*)", text):
        ds = akt.dates_in(m.group(3))
        if len(ds) < 2:
            continue
        sem = ("SoSe " if m.group(1) == "Sommer" else "WiSe ") + m.group(2)
        for label, d in ((f"Vorlesungsbeginn {sem}", ds[0][0]), (f"Letzter Vorlesungstag {sem}", ds[1][0])):
            if today <= d <= today + dt.timedelta(days=horizon):
                out.append({"titel": label, "date": d.isoformat(), "days_left": (d - today).days,
                            "text": f"{sem}: {ds[0][0]:%d.%m.%Y} bis {ds[1][0]:%d.%m.%Y}", "url": r["url"],
                            "source_title": ranking.nice_title(r["title"], ""), "scope": "public"})
    return sorted(out, key=lambda x: x["date"])[:2]


def frist(db, f: dict, scopes: list[str], today: dt.date, horizon: int = 150) -> dict | None:
    """Naechster kommender Termin fuer eine kuratierte Frist - live aus der aktuellen Fassung der Quelle.
    f: {titel, suche, muss ("A|B": muss im Datumssatz stehen), auch (zweite Wortgruppe),
        quelle als Regex auf die URL; kurs (Regex auf den Quellentitel, z. B. Moodle-Kursname), nicht (Regex: Satz verwerfen), horizont}"""
    must = [a.strip() for a in f.get("muss", "").split("|") if a.strip()]
    groups = [must] if must else query_groups(f["suche"])
    extra = [[a.strip() for a in f["auch"].split("|") if a.strip()]] if f.get("auch") else []
    must_re = re.compile("|".join(re.escape(a) for a in must), re.I) if must else None
    quelle = re.compile(f["quelle"], re.I) if f.get("quelle") else None
    kurs = re.compile(f["kurs"], re.I) if f.get("kurs") else None
    nicht = re.compile(f["nicht"], re.I) if f.get("nicht") else None
    res = ranking.rank(db, f["suche"], scopes, limit=8, today=today)
    best = None
    for r in res["rows"][:8]:
        if quelle and not quelle.search(r["url"]):
            continue
        if kurs and not kurs.search(r["title"] or ""):
            continue
        if r["_akt"]["note"]:          # veraltet (alter Semester-Titel, ALT-Kurs ...) -> nicht verwenden
            continue
        full = db.get(r["url"])
        text = _unglue((full["text"] if full else "") or "")
        for it in akt.timeline_items(text, groups + extra, today, max_days=horizon):
            if must_re and not must_re.search(it["text"]):     # Stichwort muss im gezeigten Satz stehen
                continue
            if nicht and nicht.search(it["text"]):
                continue
            # fruehester Termin; bei gleichem Datum der passendste, dann der kuerzeste (sauberste) Satz
            it = {**it, "mess": len(akt.dates_in(it["text"])) + 3 * bool(re.search(r"www\.|https?:", it["text"]))
                  + 2 * it["text"].startswith("…")}
            if best is None or (it["date"], -it["score"], it["mess"], len(it["text"])) < \
                    (best["date"], -best["score"], best["mess"], len(best["text"])):
                best = {**it, "url": r["url"], "title": r["title"], "scope": r["scope"]}
    if not best:
        return None
    return {"titel": f["titel"], "date": best["date"].isoformat(), "days_left": (best["date"] - today).days,
            "text": best["text"], "url": best["url"],
            "source_title": ranking.nice_title(best["title"], ""), "scope": best["scope"]}


def fristen(db, stage: str | None, scopes: list[str], today: dt.date) -> list[dict]:
    cfg = config()
    defs = list(cfg.get("allgemein", {}).get("fristen", []))
    if stage and stage in cfg.get("abschnitte", {}):
        defs = cfg["abschnitte"][stage].get("fristen", []) + defs
    out, seen = [], set()
    for f in defs:
        if not isinstance(f, dict):
            continue
        try:
            its = vorlesungszeiten(db, today) if f.get("typ") == "vorlesungszeiten" else \
                [frist(db, f, scopes, today, int(f.get("horizont", 150)))]
        except Exception:  # noqa: BLE001
            log.exception("Frist %s", f.get("titel"))
            continue
        for it in its:
            if it and (it["date"], it["titel"]) not in seen and (it["date"], it["url"], it["text"]) not in seen:
                seen.add((it["date"], it["titel"]))
                seen.add((it["date"], it["url"], it["text"]))
                out.append(it)
    return sorted(out, key=lambda x: x["date"])


def links(stage: str | None) -> list[dict]:
    cfg = config()
    own = cfg.get("abschnitte", {}).get(stage, {}).get("links", []) if stage else []
    return own + cfg.get("allgemein", {}).get("links", [])


# ---------------------------------------------------------------- Stundenplan: als Naechstes, Pruefungen
_EXAM = re.compile(r"Klausur|Pr[üu]fung(?!s(einteilung|ank[üu]ndigung|amt))|OSCE|Testat|Staatsexamen|\bM[123]\b(?!\d)",
                   re.I)
_NOEXAM = re.compile(r"Abmeldung|Einteilung|H[öo]rsaaleinteilung|Einsicht|Vorbereitung|Probe|Simulation|Proband", re.I)


def nice_event_title(t: str) -> str:
    t = re.sub(r"^\s*7M\d{4}\s*[-–]?\s*", "", t or "")
    parts = [p.strip() for p in re.split(r"\s+-\s+", t) if p.strip()]
    out: list[str] = []
    for p in parts:               # "Gruppe D6a - Gruppe D6a" -> einmal
        if p not in out:
            out.append(p)
    return " – ".join(out)[:140]


def upcoming_events(events: list[dict], today: dt.date, now_hm: str, days: int = 7, limit: int = 8) -> list[dict]:
    end = today + dt.timedelta(days=days)
    out = []
    for e in events:
        d = str(e.get("date"))[:10]
        try:
            dd = dt.date.fromisoformat(d)
        except ValueError:
            continue
        if dd < today or dd > end or (dd == today and (e.get("end") or "23:59") < now_hm):
            continue
        out.append({**e, "title": nice_event_title(e.get("title", "")), "raw_title": e.get("title", "")})
    out.sort(key=lambda e: (e["date"], e.get("start") or ""))
    return out[:limit]


def exams(events: list[dict], today: dt.date, days: int = 100) -> list[dict]:
    end = today + dt.timedelta(days=days)
    out, seen = [], set()
    for e in events:
        t = e.get("title") or ""
        if not _EXAM.search(t) or _NOEXAM.search(t):
            continue
        try:
            dd = dt.date.fromisoformat(str(e.get("date"))[:10])
        except ValueError:
            continue
        if not today <= dd <= end:
            continue
        key = (dd, nice_event_title(t))
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": dd.isoformat(), "days_left": (dd - today).days, "start": e.get("start"),
                    "title": key[1], "location": e.get("location")})
    return sorted(out, key=lambda x: (x["date"], x.get("start") or ""))[:8]


# ---------------------------------------------------------------- Neu in deinen Kursen (Moodle-Ankuendigungen)
def news(db, courses: list[dict], stage: str | None, today: dt.date, days: int = 21, limit: int = 6) -> list[dict]:
    want = None
    if stage and stage.startswith("modul"):
        want = stage[5:]
    recent = today - dt.timedelta(days=30)
    scopes = []
    for c in courses:
        name = re.sub(r"&amp;", "&", c.get("name") or "")
        m = _MODUL.search(name)
        if m and want:
            if _modul_key(m)[5:] != want:          # Kurs eines anderen Moduls -> fuer diesen Abschnitt nicht "neu"
                continue
            scopes.append(f"moodle:{c['course_id']}")
            continue
        la = c.get("last_access")
        if la and str(la)[:10] >= recent.isoformat():
            scopes.append(f"moodle:{c['course_id']}")
    if not scopes:
        return []
    since = (today - dt.timedelta(days=days)).isoformat()
    q = ",".join("?" * len(scopes))
    with db._lock:
        rows = db.db.execute(f"SELECT url, title, text, modified, scope FROM docs WHERE kind='forum' AND scope IN ({q}) "
                             f"AND modified >= ? ORDER BY modified DESC LIMIT ?", (*scopes, since, limit * 3)).fetchall()
    out, seen = [], set()
    for r in rows:
        parts = [p.strip() for p in (r["title"] or "").split("›")]
        subject = parts[-1] if parts else r["title"]
        if subject.lower() in seen:
            continue
        seen.add(subject.lower())
        body = re.sub(r"\s+", " ", r["text"] or "")
        body = body.replace(r["title"] or "", "").strip()
        out.append({"title": subject, "course": parts[0] if len(parts) > 1 else "", "date": r["modified"],
                    "url": r["url"], "snippet": body[:220]})
        if len(out) >= limit:
            break
    return out
