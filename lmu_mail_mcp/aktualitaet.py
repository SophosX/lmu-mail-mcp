"""Aktualitaet von Treffern: vergangene vs. kommende Termine.

Grundsaetze (bewusst vorsichtig, damit Dauerhaftes nicht verschwindet):
* Ein Dokument gilt nur bei klaren Belegen als veraltet:
  - Titel/Dateiname nennt nur vergangene Semester oder Jahre ("PANK WiSe 2023-24 ...", "M4_2024_pruefung.pdf"),
  - alter Moodle-Kurs ("(ALT) ..."),
  - Ankuendigung (Forum) aelter als 6 Monate,
  - nur bei Wann-/Frist-Fragen: alle Termine im Text liegen in der Vergangenheit (nicht bei laufend gepflegten
    Webseiten, deren Text auch Historisches enthalten darf).
  Erwaehnungen wie "seit dem WS 15/16", "Satzung vom 01.10.2014", "Stand: ..." zaehlen NICHT als Termine.
* Kommende Termine im Text, die zur Frage passen, ergeben die Zeitleiste "Kommende Termine".
"""

from __future__ import annotations

import datetime as dt
import re

MONTHS = {"januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}
_M = "|".join(MONTHS)
_NUM = re.compile(r"(?<![\d.])(\d{1,2})\.\s?(?:[-–/]\s?\d{1,2}\.\s?)?(\d{1,2})\.\s?(20\d{2})(?!\d)")
_TXT = re.compile(r"(?<![\d.])(\d{1,2})\.\s*(?:(?:[-–/]|bis)\s*\d{1,2}\.\s*)?(" + _M + r")\s+(20\d{2})(?!\d)", re.I)
_ISO = re.compile(r"(?<![\d-])(20\d{2})-(\d{2})-(\d{2})(?![\d-])")
# Datumsangaben, die keine Termine sind (Historie, Fassungen, Stand)
_NOT_EVENT = re.compile(r"(seit|vom|stand|fassung|in kraft|geändert|geaendert|gültig ab|gueltig ab|zuletzt|erstellt|"
                        r"veröffentlicht|veroeffentlicht|datum|ausgabe|bekanntmachung)\W{0,3}(\w+\W{1,3}){0,2}$", re.I)
_SOSE = re.compile(r"\b(?:SoSe|Sommersemester|SS)\s*[-_]?\s*(20\d{2}|\d{2})\b", re.I)
_WISE = re.compile(r"\b(?:WiSe|Wintersemester|WS)\s*[-_]?\s*(20\d{2}|\d{2})\s*[/_-]\s*(?:20)?\d{2}\b", re.I)
_YEAR = re.compile(r"(?<![\d.])(20[0-3]\d)(?![\d.])")
# Stufe 2: ausdrueckliche Zeitfrage; Stufe 1: zeitgebundenes Thema (Pruefung, Anmeldung ...)
_WHEN = re.compile(r"\b(wann|frist\w*|termin\w*|deadline|datum|bis wann|ab wann|wie lange noch|n(ä|ae)chste[nrs]?|"
                   r"stichtag\w*|zeitraum|zeitplan|anmeldeschluss|anmeldefrist\w*|bewerbungsfrist\w*)\b", re.I)
_TOPIC = re.compile(r"\b(anmeld\w*|bewerb\w*|r(ü|ue)ckmeld\w*|zur(ü|ue)ckmeld\w*|klausur\w*|pr(ü|ue)fung(?!sangst)\w*|"
                    r"physikum|staatsexamen\w*|m[123]|einschreib\w*|immatrikul\w*)\b", re.I)
LEGAL = re.compile(r"ordnung|satzung|gesetz|äappro|aeappro|richtlinie|verordnung", re.I)
TIME_SENSITIVE = {"forum"}


def dates_in(text: str) -> list[tuple[dt.date, int]]:
    """Alle Datumsangaben (Termine) mit Position; Bereiche "16./17. März" -> erster Tag."""
    out: list[tuple[dt.date, int]] = []
    seen: set[int] = set()
    for m in _TXT.finditer(text):
        try:
            out.append((dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))), m.start()))
            seen.update(range(m.start(), m.end()))
        except ValueError:
            pass
    for m in _NUM.finditer(text):
        if m.start() in seen:
            continue
        try:
            out.append((dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))), m.start()))
        except ValueError:
            pass
    for m in _ISO.finditer(text):
        try:
            out.append((dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))), m.start()))
        except ValueError:
            pass
    return out


def event_dates(text: str, today: dt.date | None = None) -> list[tuple[dt.date, int]]:
    """Wie dates_in, aber vergangene Daten mit Historien-/Fassungsangabe ("seit", "Satzung vom", "Stand" ...) fallen
    weg. Kommende Daten sind immer Termine ("Vorlesungszeit vom 12.04. bis ..." bleibt)."""
    today = today or dt.date.today()
    return [(d, p) for d, p in dates_in(text)
            if d >= today or not _NOT_EVENT.search(text[max(0, p - 40):p])]


def semesters_in(text: str) -> list[tuple[str, dt.date]]:
    """Erwaehnte Semester -> (Bezeichnung, Semesterende)."""
    out = []
    for m in _SOSE.finditer(text):
        y = int(m.group(1))
        y = y + 2000 if y < 100 else y
        out.append((f"SoSe {y}", dt.date(y, 9, 30)))
    for m in _WISE.finditer(text):
        y = int(m.group(1))
        y = y + 2000 if y < 100 else y
        out.append((f"WiSe {y}/{str(y + 1)[2:]}", dt.date(y + 1, 3, 31)))
    return out


def when_intent(query: str) -> int:
    """2 = ausdrueckliche Zeitfrage ("Wann ...", "Frist"), 1 = zeitgebundenes Thema, 0 = sonst."""
    return 2 if _WHEN.search(query) else 1 if _TOPIC.search(query) else 0


def assess(row: dict, text: str, today: dt.date | None = None, intent: bool = False) -> dict:
    """-> {factor, note, upcoming: [date, ...]}"""
    today = today or dt.date.today()
    if str(row.get("scope", "")).startswith("altfragen:"):      # alte Klausurfragen sind gerade der Zweck
        return {"factor": 1.0, "note": None, "upcoming": []}
    title = row.get("title") or ""
    kind = row.get("kind") or ""
    live_page = kind == "page" and row.get("scope") == "public"
    legal = bool(LEGAL.search(title))
    ev = [d for d, _ in event_dates(text[:300000], today) if dt.date(2000, 1, 1) <= d <= today + dt.timedelta(days=3 * 365)]
    upcoming = sorted({d for d in ev if d >= today})
    past = [d for d in ev if d < today]
    factor, notes = 1.0, []

    # Zusammenfassungen/Lernmaterial und Vorlesungsaufzeichnungen altern nicht mit dem Semester
    material = row.get("source") in ("studi-drive", "medien:drive") or (row.get("scope") or "").startswith("video")
    if not legal and not upcoming and not material:
        # A) Titel/Dateiname: nur vergangene Semester oder Jahre
        sems = semesters_in(title)
        years = [int(y) for y in _YEAR.findall(re.sub(r"\d{1,2}\.\d{1,2}\.20\d{2}", " ", title))]
        if sems and all(end < today for _, end in sems):
            factor *= 0.35
            notes.append(f"betrifft {max(sems, key=lambda s: s[1])[0]}")
        elif years and max(years) < today.year:
            factor *= 0.5
            notes.append(f"von {max(years)}")
        # B) alter Moodle-Kurs
        if re.search(r"\(ALT\)|^ALT\b", title):
            factor *= 0.4
            notes.append("alter Kurs")
        # C) Ankuendigungen altern
        if kind in TIME_SENSITIVE and row.get("modified"):
            try:
                d = dt.date.fromisoformat(str(row["modified"])[:10])
                if (today - d).days > 180:
                    factor *= 0.5
                    notes.append(f"Ankündigung vom {d.strftime('%d.%m.%Y')}")
            except ValueError:
                pass
        # D) nur bei Wann-Fragen: Dokument nennt ausschliesslich vergangene Termine
        if intent and not notes and past and not live_page and (today - max(past)).days > 30:
            factor *= 0.5
            notes.append(f"Termine vorbei (zuletzt {max(past).strftime('%d.%m.%Y')})")
    return {"factor": factor, "note": "; ".join(notes) or None, "upcoming": upcoming[:5]}


# --------------------------------------------------------------------------- Zeitleiste "Kommende Termine"
def _sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in re.finditer(r"(?<![0-9])(?<!\b[a-zA-Z])[.!?](?=\s+[A-ZÄÖÜ„\"(•-])|\n", text):
        out.append((start, m.end()))
        start = m.end()
    out.append((start, len(text)))
    return [(s, e) for s, e in out if text[s:e].strip()]


def _matcher(groups: list[list[str]]):
    pats = []
    for g in groups:
        alts = []
        for a in g:
            a = re.sub(r'["*]', "", a).strip().lower()
            if not a:
                continue
            alts.append(r"\b" + re.escape(a) + r"\b" if len(a) < 4 else re.escape(a))
        if alts:
            pats.append(re.compile("|".join(alts), re.I))
    return pats


def _clean(s: str) -> str:
    s = re.sub(r"(?m)^\s*Typ: \w+\s*$", "", s)
    s = re.sub(r"<https?://[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip(" -• ")


def timeline_items(text: str, groups: list[list[str]], today: dt.date | None = None,
                   max_days: int = 400) -> list[dict]:
    """Saetze mit kommenden Terminen, die zur Frage passen: [{date, text, score}]."""
    today = today or dt.date.today()
    pats = _matcher(groups)
    if not pats:
        return []
    # PDF-Zeilenumbrueche mitten im Satz zusammenziehen (gleiche Laenge -> Positionen bleiben gueltig)
    text = re.sub(r"(?<![.:!?;])\n(?=[a-zäöüß(§0-9])", " ", text)
    need = min(len(pats), 2)
    sents = _sentences(text)
    by_sent: dict[int, tuple[dt.date, int]] = {}
    for d, pos in event_dates(text, today):
        if not (today <= d <= today + dt.timedelta(days=max_days)):
            continue
        i = next((k for k, (s, e) in enumerate(sents) if s <= pos < e), None)
        if i is not None and (i not in by_sent or d < by_sent[i][0]):
            by_sent[i] = (d, pos)
    out = []
    for i, (d, pos) in by_sent.items():
        def matched(k: int) -> set[int]:
            if not 0 <= k < len(sents):
                return set()
            seg = text[sents[k][0]:sents[k][1]]
            return {j for j, p in enumerate(pats) if p.search(seg)}
        here, nxt, prev = matched(i), matched(i + 1), matched(i - 1)
        window = here | nxt | prev
        head_short = i > 0 and len(text[sents[i - 1][0]:sents[i - 1][1]].strip()) < 120
        # Begriff im Datumssatz, im Folgesatz oder in einer kurzen Ueberschrift davor (Tabellen wie im Merkblatt)
        if len(window) < need or not (here or nxt or (prev and head_short)):
            continue
        s0 = sents[i][0]
        head = text[sents[i - 1][0]:sents[i - 1][1]] if i > 0 else ""
        if prev and not here and len(head.strip()) < 90:      # kurze Ueberschrift davor als Kontext
            s0 = sents[i - 1][0]
        e0 = sents[i + 1][1] if (nxt and not here) else sents[i][1]
        sent = _clean(text[s0:e0])
        if len(sent) > 280:      # um das Datum herum kuerzen
            rel = max(0, pos - s0 - 120)
            sent = ("… " if rel else "") + _clean(text[s0 + rel:s0 + rel + 260]) + " …"
        out.append({"date": d, "text": sent, "score": 2 * len(here) + len(window)})
    return out
