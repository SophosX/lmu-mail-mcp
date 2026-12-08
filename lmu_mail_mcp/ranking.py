"""Rangfolge der Wissenssuche - gemeinsam fuer Bots (lmu_suche), Web (/api/web/search) und Tests.

Ablauf: hybride Suche (FTS + Vektoren) -> Dubletten weg -> Aktualitaet bewerten (aktualitaet.py) -> neu sortieren
-> Zeitleiste "Kommende Termine" aus den besten aktuellen Treffern.
"""

from __future__ import annotations

import datetime as dt
import re

from . import aktualitaet as akt
from .hybrid import hybrid_search
from .wissen import query_groups


def _fold(w: str) -> str:
    return w.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")


def own_groups(query: str) -> list[list[str]]:
    """Stichwortgruppen nur aus Varianten der Woerter, die wirklich in der Frage stehen (fuer Mail-Suche und
    Markierungen). Synonyme wie "M1" oder "Antrag" stehen in fast jeder Mail und machen Treffer wertlos."""
    words = [_fold(w) for w in re.findall(r"[\wäöüÄÖÜß]+", query) if len(w) >= 4]
    if re.search(r"\bmeld\w*\b.*\bzur(ü|ue)ck\b", query.lower()):
        words.append("rueckmeldung")
    out = []
    for g in query_groups(query):
        alts = [re.sub(r'["*]', "", a).strip() for a in g]
        keep = [a for a in alts if len(a) >= 4 and any(w.startswith(_fold(a)[:5]) or _fold(a).startswith(w[:5])
                                                        or _fold(a) in w for w in words)]
        if keep:
            out.append(keep[:4])
    return out


_MAIL_META = re.compile(r"^(e?-?mails?|nachricht\w*|geschickt|geschrieben|schrieb\w*|schick\w*|gesendet|sendet\w*|"
                        r"k(ue|ü)rzlich|letzte\w*|neueste\w*|neulich|zuletzt|heute|gestern|postfach|inbox|telegram|"
                        r"gruppe\w*|chat\w*|steht|stand|wegen|bezueglich|bezüglich)$", re.I)
PERSONAL = re.compile(r"\b(e-?mails?|mail|postfach|nachricht\w*|geschrieben|geschickt|schrieb|telegram|gruppe|chat|"
                      r"whatsapp|hat mir|mir geschickt|an mich)\b", re.I)
# persoenliche Daten im Spiel (Noten, eigener Stundenplan, eigene Kurse ...) -> keine Web-Suche anbieten
PERSONAL_DATA = re.compile(r"\b(mein\w*|mir|mich|ich|habe ich|hab ich|noten?|ergebnis\w*|bestanden|punkte|"
                           r"stundenplan|kalender|gebucht\w*|meine kurse)\b", re.I)


def mail_groups(query: str) -> list[list[str]]:
    """Fuer die Mail-Suche: eigene Woerter ohne Meta-Woerter ("Mail", "geschickt", "kuerzlich" ...).
    "Was hat der Mohammed kuerzlich per Mail geschickt?" -> [["mohammed"]] (TEXT durchsucht auch den Absender)."""
    groups = [g for g in own_groups(query) if not all(_MAIL_META.match(_fold(a)) or _MAIL_META.match(a) for a in g)]
    return groups or own_groups(query)


def term_key(query: str) -> str:
    """Stabiler, anonymer Schluessel einer Frage: erste Variante je Begriffsgruppe, sortiert ("anmeld|physikum")."""
    return "|".join(sorted({_fold(g[0]) for g in own_groups(query) if g}))


def highlight_terms(query: str) -> list[str]:
    terms = {a for g in own_groups(query) for a in g}
    return sorted(terms, key=len, reverse=True)[:16]


# --------------------------------------------------------------------------- lesbare Titel
_SUFFIX = re.compile(r"\s*[-–|:]\s*(LMU München|Medizinische Fakultät|MeCuMplus|Fachschaft Medizin|Regierung von "
                     r"Oberbayern|www\.impp\.de|Studierendenwerk München Oberbayern|LMU Klinikum)\s*$", re.I)
_GENERIC = re.compile(r"^(zentrale universitätsverwaltung|ludwig-maximilians|lmu |microsoft word|>>|…|\.{3}|hp\d|"
                      r"untitled|titel|seite \d|dokument\d*)", re.I)
_UPPER = {"m1", "m2", "m3", "pj", "ss", "ws", "lmu", "faq", "osce", "äappro", "impp", "lpa", "bafög", "wise", "sose"}


def pretty_filename(fname: str) -> str:
    base = re.sub(r"\.(pdf|docx?|pptx?|indd|odt)$", "", fname, flags=re.I)
    base = re.sub(r"[_\-]+", " ", base)
    words = [w for w in base.split() if not re.fullmatch(r"\d{6,}|[0-9a-f]{12,}|v\d+|web|final|online", w, re.I)]
    out = []
    for w in words:
        lw = w.lower()
        out.append(w.upper() if lw in _UPPER else (w[:1].upper() + w[1:] if w.islower() else w))
    return " ".join(out).strip() or fname


def nice_title(title: str, kind: str = "") -> str:
    t = (title or "").strip()
    for _ in range(3):
        t2 = _SUFFIX.sub("", t)
        if t2 == t:
            break
        t = t2
    m = re.match(r"^(.*?)\s*\(([^()]+\.(?:pdf|docx?|pptx?|indd|odt))\)\s*$", t, re.I)
    if m:
        head, fname = m.group(1).strip(), m.group(2)
        t = pretty_filename(fname) if (len(head) < 8 or _GENERIC.search(head) or head.isupper()) else head
    elif re.search(r"\.(pdf|docx?|indd)$", t, re.I) or _GENERIC.search(t):
        t = pretty_filename(t.split(" › ")[-1]) if " › " not in t else t
    return t


# --------------------------------------------------------------------------- Rangfolge
_BOILER = re.compile(r"^(datenschutz|impressum|barrierefrei|cookie|sitemap|newsletter|kontakt\b|nutzungsbedingungen)",
                     re.I)

def rank(db, query: str, scopes: list[str], *, limit: int = 10, today: dt.date | None = None) -> dict:
    """-> {rows: [...mit _akt], timeline: [...], passages: {url: (chunk, aehnlichkeit)}, intent: 0|1|2}"""
    today = today or dt.date.today()
    intent = akt.when_intent(query)
    groups = query_groups(query)
    psg: dict = {}
    rows = hybrid_search(db, query, scopes, limit=limit * 4, passages=psg)
    if intent:   # Zeitbezug: auch tiefer liegende Stichwort-Treffer pruefen - sie koennten den aktuellen Termin nennen
        have = {r["url"] for r in rows}
        rows += [r for r in db.search(query, scopes, limit=100) if r["url"] not in have]
    seen: set[str] = set()
    cand = []
    try:
        signals = db.signals_for(term_key(query))
    except Exception:  # noqa: BLE001  (z. B. alte DB ohne Tabelle)
        signals = {}
    for pos, r in enumerate(rows):
        full = db.get(r["url"])
        text = (full["text"] if full else None) or r.get("snip") or ""
        key = re.sub(r"\W+", "", (r.get("title") or "").lower())[:60] + re.sub(r"\s+", " ", text[:1500])
        if key in seen:          # gleiche Seite unter zwei Adressen (…/ und …/index.html)
            continue
        seen.add(key)
        extra = pos >= limit * 4                    # nur fuer den Zeitbezug nachgeladen
        a = akt.assess(r, text, today, intent)
        if _BOILER.search(r.get("title") or "") and not _BOILER.search(query):
            a = {**a, "factor": a["factor"] * 0.3}      # Datenschutz/Impressum & Co. nur, wenn danach gefragt
        items = akt.timeline_items(text, groups, today) if intent and a["upcoming"] and not a["note"] else []
        if extra and not items:
            continue
        f = a["factor"]
        if items:   # passende kommende Termine heben den Treffer (Zeitfrage staerker als Zeit-Thema)
            f *= 1.4 if intent == 2 else 1.25
        sig = signals.get(r["url"])
        if sig:      # Lernsignal aus KI-Antworten: zitiert -> hoch, oft gezeigt aber nie zitiert -> leicht runter
            shown, cited = sig
            f *= 1 + 0.2 * min(cited, 3) if cited else (0.85 if shown >= 3 else 1.0)
        cand.append((f / (10 + pos), pos, {**r, "_akt": a, "_items": items}))
    cand.sort(key=lambda x: (-x[0], x[1]))
    results = [c[2] for c in cand[:limit]]

    # Zeitleiste: passende kommende Termine aus den 20 besten aktuellen Kandidaten (nicht nur den angezeigten)
    tl: list[dict] = []
    for order, (_, _, r) in enumerate([c for c in cand if not c[2]["_akt"]["note"]][:20]):
        for it in r["_items"]:
            tl.append({**it, "order": order, "url": r["url"], "title": r["title"], "scope": r["scope"]})
    if tl:
        best = max(it["score"] for it in tl)
        tl = [it for it in tl if it["score"] >= best - 2]
        per_day: dict = {}
        for it in tl:
            per_day.setdefault(it["date"], []).append(it)
        uniq = []
        for d, its in per_day.items():     # ein Eintrag pro Tag: unter den passendsten der knappste Satz
            top = max(i["score"] for i in its)
            uniq.append(min([i for i in its if i["score"] >= top - 2], key=lambda i: (len(i["text"]), i["order"])))
        uniq.sort(key=lambda x: (-x["score"], x["order"]))
        tl = sorted(uniq[:4], key=lambda x: x["date"])
    return {"rows": results, "timeline": tl, "passages": psg, "intent": intent}
