"""Gegenprobe: neue Fragen, die beim Abstimmen der Suche NICHT verwendet wurden."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tests.eval_wissen as ev

ev.CASES = [
    ("Bis wann muss ich mich fürs Physikum anmelden?", ["pruefungsamt-medizin", "Physikum", "physikum", "Ersten Abschnitt"]),
    ("Gibt es Kinderbetreuung für Studierende mit Kind?", ["kita", "Kita", "kinder", "Kinder", "studieren-mit-kind"]),
    ("Wo kann ich mir ein Präparierbesteck leihen?", ["Präparierbesteck", "praeparierbesteck", "pr%C3%A4parierbesteck"]),
    ("Wie komme ich an einen Platz im Studentenwohnheim?", ["wohnheim", "Wohnheim", "wohnen", "Wohnen"]),
    ("Was bringt mir das Mentoring-Programm?", ["mentor", "Mentor"]),
    ("Brauche ich einen Erste-Hilfe-Kurs fürs Physikum?", ["_appro_2002", "Erste Hilfe", "erste-hilfe", "Physikum", "1. Semester"]),
    ("Ab wie vielen Punkten habe ich das Staatsexamen bestanden?", ["bestehens", "Bestehens"]),
    ("Darf ich einen Teil vom PJ im Ausland machen?", ["pruefungsamt-medizin", "Prüfungsamt", "faqs", "FAQ", "praktisches-jahr", "PJ", "lmuexchange"]),
    ("Wann beginnt die Vorlesungszeit im Wintersemester?", ["semestertermin", "Semestertermin", "vorlesungszeit", "Vorlesungszeit", "termine"]),
    ("Wo finde ich die Ankündigungen zu den Prüfungen?", ["PrüfAnk", "Prüfungs", "pruefungs", "ankuendigung", "Ankündigung"]),
    ("Welche Autoantikörper sind typisch für einen Lupus?", ["Rheuma ›", "Immun", "Blut und Infektiologie ›", "Lupus"]),
    ("Wie behandelt man eine akute Herzinsuffizienz?", ["Kardio ›", "AINS ›", "Herzinsuffizienz", "Pharmakologie"]),
]
if __name__ == "__main__":
    for mode in (sys.argv[1:] or ["fts", "hybrid"]):
        print(f"===== {mode} ====="); ev.run(mode, "fesl.al@campus.lmu.de"); print()
