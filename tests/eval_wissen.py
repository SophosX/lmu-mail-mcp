"""Qualitaetsmessung der Wissenssuche mit realistischen Fragen (ohne Quellenangabe, oft umschrieben).

Jede Frage hat Muster (Teilstrings), von denen mindestens eines in URL oder Titel eines Top-k-Treffers vorkommen muss.
Aufruf:  venv/bin/python tests/eval_wissen.py [fts|hybrid] [email]
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CASES = [
    # --- oeffentlich, bewusst umschrieben
    ("Wie lange darf ich im PJ krank sein?", ["pj-regeln", "praktisches-jahr", "PJ und M3", "pj-und-m3"]),
    ("Was kostet die Approbation als Arzt?", ["Arzt/Ärztin; Beantragung einer Approbation"]),
    ("Bis wann muss ich mich zum zweiten Staatsexamen anmelden?", ["pruefungsamt-medizin", "Zweites Staatsexamen", "zweites-staatsexamen"]),
    ("Muss ich vor dem Studium ein Pflegepraktikum machen und wie lange?", ["pflegepraktikum", "Pflegepraktikum", "_appro_2002"]),
    ("Wie viele Monate Famulatur braucht man insgesamt?", ["_appro_2002", "famulatur", "Famulatur", "pruefungsamt-medizin"]),
    ("Kann ich ein Urlaubssemester nehmen?", ["beurlaub", "Beurlaub"]),
    ("Wie melde ich mich fürs nächste Semester zurück?", ["rueckmeld", "Rückmeld"]),
    ("Wo bekomme ich Hilfe bei Prüfungsangst?", ["beratung", "Beratung", "psycho", "Psycho"]),
    ("Bekomme ich BAföG auch wenn ich schon älter bin?", ["bafoeg", "BAföG"]),
    ("Wie werden die Plätze fürs Praktische Jahr verteilt?", ["faqs", "FAQ", "pj-portal", "PJ-Portal", "praktisches-jahr"]),
    ("Kann ich ein Tertial in Teilzeit machen?", ["faqs", "FAQ", "pj-regeln", "praktisches-jahr", "Teilzeit"]),
    ("Wer betreut meine Doktorarbeit und was steht in der Promotionsordnung?", ["promotion", "Promotion"]),
    ("Welche Wahlfächer kann ich im PJ machen?", ["pj-regeln", "praktisches-jahr", "PJ", "Wahlfach"]),
    ("Wie organisiere ich ein Auslandssemester?", ["erasmus", "Erasmus", "lmuexchange", "LMUexchange", "auslandserfahrung"]),
    ("Wann finden die schriftlichen Staatsexamina statt?", ["impp", "Prüfungstermin", "termine"]),
    ("Kann ich meinen Examensbogen nachträglich einsehen?", ["impp.de/faq", "FAQ - www.impp.de", "Akteneinsicht", "einsicht"]),
    ("Werden Leistungen von einer anderen Uni angerechnet?", ["Anrechnung", "anrechnung", "leistung_60215", "Anerkennung", "lmuexchange"]),
    # --- OC intern
    ("Wo sehe ich meine bestandenen Scheine?", ["Leistungsnachweise"]),
    ("Brauche ich einen Nachweis über meine Masernimpfung?", ["Masern"]),
    ("Muss ich eine Schweigepflichterklärung unterschreiben?", ["Schweigepflicht", "schweigepflicht"]),
    ("Was muss ich zur Untersuchung beim Betriebsarzt wissen?", ["Betriebsmedizin", "betriebsmedizin", "Arbeitsmedizinische", "Vorsorge"]),
    # --- Moodle (Kurse der Testperson)
    ("Welche Bücher empfehlen sie für die Augenheilkunde?", ["Buchempfehlung", "Lehrbücher Augenheilkunde"]),
    ("Gibt es Unterlagen zur Neuroophthalmologie?", ["Neuroophthalmologie", "Neuroophth"]),
    ("Wie läuft die OSCE-Prüfung ab?", ["OSCE"]),
    ("Gibt es Ersatztermine für verpasste Veranstaltungen im Modul 4?", ["Ersatztermin"]),
    # --- Altfragen (Inhaltsfragen)
    ("Welcher Schilddrüsenkrebs streut eher in die Lymphknoten?", ["Endo › Erkrankungen der Schilddrüse"]),
    ("Was sind typische Nebenwirkungen von Amiodaron?", ["Kardio ›", "Pharmakologie", "AINS ›"]),
    ("Welches Augentropfen-Medikament kann einen AV-Block verschlimmern?", ["Adrenerges System"]),
]


def hit(results: list[dict], patterns: list[str], k: int) -> bool:
    for r in results[:k]:
        hay = f"{r.get('url', '')} {r.get('title', '')}"
        if any(p in hay for p in patterns):
            return True
    return False


def scopes_for(email: str):
    from lmu_mail_mcp.wissen import WissenDB
    db = WissenDB(readonly=True)
    runs = db.runs()
    moodle = [s for s in runs if s.startswith("moodle:")]   # Testperson = Person, deren Kurse indexiert sind
    return db, ["public", "oc", f"altfragen:{email}", *moodle]


def run(mode: str, email: str) -> None:
    db, scopes = scopes_for(email)
    if mode == "hybrid":
        from lmu_mail_mcp.hybrid import hybrid_search
        search = lambda q: hybrid_search(db, q, scopes, limit=5)  # noqa: E731
    elif mode in ("ranked", "ranked-nofloor"):   # komplette Produkt-Rangfolge (Aktualitaet, Dubletten, Rauschfilter)
        from lmu_mail_mcp import hybrid, ranking
        if mode == "ranked-nofloor":
            hybrid.VEC_REL = 1.0
        search = lambda q: ranking.rank(db, q, scopes, limit=5)["rows"]  # noqa: E731
    else:
        search = lambda q: db.search(q, scopes, limit=5)  # noqa: E731
    h1 = h3 = h5 = 0
    t0 = time.time()
    for q, pats in CASES:
        res = search(q)
        a, b, c = hit(res, pats, 1), hit(res, pats, 3), hit(res, pats, 5)
        h1 += a
        h3 += b
        h5 += c
        mark = "✔" if b else ("~" if c else "✗")
        top = (res[0]["title"][:60] if res else "—")
        print(f" {mark} {q[:62]:62} | {top}")
    n = len(CASES)
    print(f"\n{mode}: Treffer@1 {h1}/{n}  Treffer@3 {h3}/{n}  Treffer@5 {h5}/{n}   ({(time.time() - t0) / n * 1000:.0f} ms/Frage)")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "fts", sys.argv[2] if len(sys.argv) > 2 else "fesl.al@campus.lmu.de")
