"""Offline-Tests fuer geteilte Stundenplaene (kein Netz noetig).

Ausfuehren:  /opt/lmu-mail-mcp/venv/bin/python /opt/lmu-mail-mcp/tests/test_kalender_teilen.py
"""

from __future__ import annotations

import datetime as dt
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.exceptions import InvalidTag  # noqa: E402

from lmu_mail_mcp import kalender as k  # noqa: E402
from lmu_mail_mcp import kalender_teilen as kt  # noqa: E402
from lmu_mail_mcp.store import Store  # noqa: E402

ICS = (
    "BEGIN:VCALENDAR\r\nX-WR-TIMEZONE:Europe/Berlin\r\n"
    "BEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261208T093000Z\r\nDTEND:20261208T101500Z\r\n"
    "SUMMARY:Neurologie - Vorlesung\r\nLOCATION:Hörsaal 5\r\nDESCRIPTION:Zoom: https://z/geheim\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:2\r\nDTSTART;VALUE=DATE:20261224\r\nDTEND;VALUE=DATE:20261227\r\nSUMMARY:Ferien\r\n"
    "END:VEVENT\r\nEND:VCALENDAR\r\n"
)
A, P = "fesl.al@campus.lmu.de", "p.muster@campus.lmu.de"


@dataclass
class Ctx:
    email: str
    password: str
    grant_id: str = "g_test"


class FakeAccess:
    def lock(self, key):
        import threading
        return threading.RLock()


def main() -> None:
    tmp = tempfile.mkdtemp()
    store = Store(str(Path(tmp) / "t.db"))
    events = k.parse_ical(ICS)
    alex, peter = Ctx(A, "pw-a"), Ctx(P, "pw-p")

    # Verschluesselung: nur der richtige Schluessel und der richtige Kontext oeffnen
    sk = kt.X25519PrivateKey.generate()
    blob = kt.seal(kt._pub_bytes(sk.public_key()), b"hallo", b"aad")
    assert kt.unseal(sk, blob, b"aad") == b"hallo"
    for bad in ((kt.X25519PrivateKey.generate(), b"aad"), (sk, b"anders")):
        try:
            kt.unseal(bad[0], blob, bad[1])
            raise AssertionError("haette scheitern muessen")
        except InvalidTag:
            pass

    # Ohne Freigabe: nichts wird abgelegt, kein Schluessel
    assert kt.publish(store, A, events, 1000.0) == 0
    kt.ensure_viewer_key(store, peter)
    assert store.get_pref(P, kt.PK_PREF) is None

    # Freigabe Alexander -> Peter; Peter hat noch keinen Schluessel -> noch keine Kopie
    store.add_calendar_share(A, P, "Alexander Fesl")
    assert kt.publish(store, A, events, 1000.0) == 0
    try:
        kt.read(store, peter, A)
        raise AssertionError("NotYet erwartet")
    except kt.NotYet:
        pass
    assert store.get_pref(P, kt.PK_PREF)                       # read() hat den Schluessel angelegt

    # Jetzt Kopie schreiben und lesen; Beschreibung wird nicht geteilt
    assert kt.publish(store, A, events, 1000.0) == 1
    assert kt.publish(store, A, events, 1000.0) == 0            # unveraendert -> nichts neu
    got, fetched = kt.read(store, peter, A)
    assert fetched == 1000.0 and len(got) == 2
    assert got[0].title == "Neurologie - Vorlesung" and got[0].location == "Hörsaal 5"
    assert got[0].description == "" and "geheim" not in str(store.get_calendar_snapshot(A, P)["blob"])
    assert got[0].start == events[0].start and got[1].all_day and got[1].start == dt.date(2026, 12, 24)
    d = got[0].to_dict(False)
    assert d["start"] == "10:30" and d["end"] == "11:15" and "description" not in d

    # Alexander selbst (keine Freigabe Peter -> Alexander) kann nichts lesen
    assert kt.resolve(store, A, "Peter") is None

    # Namen aufloesen
    assert kt.resolve(store, P, "Alexander")["owner"] == A
    assert kt.resolve(store, P, "fesl.al")["owner"] == A
    assert kt.resolve(store, P, A.upper())["owner"] == A
    assert kt.resolve(store, P, "Fesl Alexander")["owner"] == A
    assert kt.resolve(store, P, "Maria") is None

    # Peter aendert sein LMU-Passwort: alter Schluessel nicht mehr zu oeffnen -> neues Paar, Kopie neu
    peter2 = Ctx(P, "neues-pw")
    try:
        kt.read(store, peter2, A)
        raise AssertionError("NotYet erwartet")
    except kt.NotYet:
        pass
    assert kt.publish(store, A, events, 1000.0) == 1            # neuer Schluessel -> neu verschluesselt
    assert len(kt.read(store, peter2, A)[0]) == 2

    # Integration: CalendarService.events() legt beim eigenen Abruf (auch aus dem Cache) die Kopie ab
    svc = k.CalendarService(store, FakeAccess(), cache_minutes=30)
    svc._cache[alex.grant_id] = k.Cached(2000.0 + 10 ** 10, events)   # frischer Cache-Eintrag
    svc.events(alex)
    assert store.get_calendar_snapshot(A, P)["fetched"] == 2000.0 + 10 ** 10

    # Umgekehrt: Peter teilt mit Alexander; Alexanders Schluessel entsteht beim eigenen Abruf
    store.add_calendar_share(P, A, "Peter Muster")
    svc._cache["g_alex2"] = k.Cached(3000.0 + 10 ** 10, events)
    svc.events(Ctx(A, "pw-a", "g_alex2"))
    assert store.get_pref(A, kt.PK_PREF)
    svc._cache["g_peter"] = k.Cached(3000.0 + 10 ** 10, events)
    svc.events(Ctx(P, "neues-pw", "g_peter"))
    assert len(kt.read(store, alex, P)[0]) == 2

    # Fehler in der Freigabe duerfen den eigenen Abruf nie stoeren
    orig = kt.publish
    kt.publish = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("kaputt"))
    try:
        assert svc.events(alex)[0] == events
    finally:
        kt.publish = orig

    # Freigabe entfernen -> Kopie weg, neue Kopien werden nicht mehr geschrieben
    assert store.remove_calendar_share(A, P) == 1
    assert store.get_calendar_snapshot(A, P) is None
    store.save_calendar_snapshot(A, P, 1.0, "00", b"x")
    assert store.get_calendar_snapshot(A, P) is None

    # Person loeschen -> Freigaben und Kopien weg
    store.delete_user(P)
    assert not store.calendar_shares(owner=P) and not store.calendar_shares(viewer=P)
    print("OK test_kalender_teilen")


if __name__ == "__main__":
    main()
