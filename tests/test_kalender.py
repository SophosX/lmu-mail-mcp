"""Offline-Tests fuer Stundenplan/VPN-Bausteine (kein Netz noetig).

Ausfuehren:  /opt/lmu-mail-mcp/venv/bin/python /opt/lmu-mail-mcp/tests/test_kalender.py
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lmu_mail_mcp import kalender as k  # noqa: E402
from lmu_mail_mcp import mwn  # noqa: E402

ICS = (
    "BEGIN:VCALENDAR\r\nPRODID:test\r\nX-WR-TIMEZONE:Europe/Berlin\r\n"
    "BEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261208T093000Z\r\nDTEND:20261208T101500Z\r\n"
    "SUMMARY:Neurologie - Vorlesung\r\nLOCATION:Hörsaal 5\r\nDESCRIPTION:Dozent: X\\nZoom: https://z/1\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:2\r\nDTSTART;VALUE=DATE:20261224\r\nDTEND;VALUE=DATE:20261227\r\n"
    "SUMMARY:Ferien\\, frei\r\n  lang\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:3\r\nDTSTART;TZID=Europe/Berlin:20260701T090000\r\nDTEND;TZID=Europe/Berlin:20260701T1000"
    "00\r\nSUMMARY:Sommer lokal\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:4\r\nSUMMARY:kaputt ohne Start\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)

WG_HTML = """<html><body><h1>Konfiguration</h1><pre>[Interface]
PrivateKey = YAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk=
Address = 10.153.155.33/24, fd00:4:5::21/64
DNS = 10.156.33.53

[Peer]
PublicKey = xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
PresharedKey = 1KvO8pT6ql8C1tgfNuLRbYzqH6kvW0mJWmY4m5d9f6w=
AllowedIPs = 10.0.0.0/8, 141.84.0.0/16, 2001:4ca0::/32
Endpoint = eduvpn-n04.srv.lrz.de:51820</pre><img src="qr"></body></html>"""

PORTAL_HOME = """<table class="tbl"><tbody>
<tr><td><span title="lmu-split-ov">MWN Split-Tunnel</span></td><td><span title="eigenes Handy">eigenes Handy</span></td>
<td><span title="2027">2027-03-07</span></td><td><form><input type="hidden" name="action" value="delete_config">
<input type="hidden" name="connectionId" value="AAA+/="></form></td></tr>
<tr><td><span title="lmu-split-wg">MWN Split-Tunnel WG</span></td><td><span title="LMU-Bruecke claude.ai abc123">x</span></td>
<td><span title="2027">2027-03-07</span></td><td><form><input type="hidden" name="action" value="delete_config">
<input type="hidden" name="connectionId" value="BBB="></form></td></tr>
</tbody></table>"""


def test_parse_ical():
    ev = k.parse_ical(ICS)
    assert [e.uid for e in ev] == ["3", "1", "2"], [e.uid for e in ev]  # sortiert, kaputter Termin ignoriert
    lec = next(e for e in ev if e.uid == "1").to_dict(True)
    assert lec["start"] == "10:30" and lec["end"] == "11:15" and lec["weekday"] == "Dienstag", lec  # UTC -> MEZ
    assert lec["description"] == "Dozent: X\nZoom: https://z/1"
    summer = next(e for e in ev if e.uid == "3").to_dict(False)
    assert summer["start"] == "09:00" and "description" not in summer, summer  # Sommerzeit, lokale TZID
    hol = next(e for e in ev if e.uid == "2").to_dict(False)
    assert hol["all_day"] and hol["end_date"] == "2026-12-26" and hol["title"] == "Ferien, frei lang", hol


def test_select():
    ev = k.parse_ical(ICS)
    assert [e.uid for e in k.select(ev, dt.date(2026, 12, 8), dt.date(2026, 12, 8))] == ["1"]
    assert [e.uid for e in k.select(ev, dt.date(2026, 12, 25), dt.date(2026, 12, 25))] == ["2"]  # mehrtaegig
    assert [e.uid for e in k.select(ev, dt.date(2026, 1, 1), dt.date(2026, 12, 31), "zoom NEUROLOGIE")] == ["1"]
    assert k.select(ev, dt.date(2026, 1, 1), dt.date(2026, 12, 31), "neurologie klausur") == []


def test_parse_wireguard_from_html():
    c = mwn.parse_wireguard(WG_HTML, 123.0)
    assert c.address == "10.153.155.33/24"
    assert c.endpoint == "eduvpn-n04.srv.lrz.de:51820"
    assert c.allowed_ips == ["10.0.0.0/8", "141.84.0.0/16", "2001:4ca0::/32"]
    assert c.preshared_key and c.expires == 123.0
    assert mwn.VpnConfig.from_json(c.to_json()) == c


def test_parse_wireguard_incomplete():
    try:
        mwn.parse_wireguard("[Interface]\nPrivateKey = x\n", 0)
    except mwn.MwnError:
        return
    raise AssertionError("unvollstaendige Konfiguration nicht erkannt")


def test_portal_configs():
    cs = mwn.portal_configs(PORTAL_HOME)
    assert cs == [{"id": "AAA+/=", "name": "eigenes Handy"}, {"id": "BBB=", "name": "LMU-Bruecke claude.ai abc123"}], cs
    assert mwn.bridge_tag("eigenes Handy") is None
    assert mwn.bridge_tag("LMU-Bruecke claude.ai abc123") == "abc123"


def test_feed_url_guard():
    assert k.FEED_RE.match("https://www.oc.med.uni-muenchen.de/de/oc_event/scheduler/ical/61746/" + "a" * 32)
    for bad in ("http://www.oc.med.uni-muenchen.de/de/oc_event/scheduler/ical/1/" + "a" * 32,
                "https://evil.example/de/oc_event/scheduler/ical/1/" + "a" * 32,
                "https://www.oc.med.uni-muenchen.de/de/oc_event/scheduler/ical/1/../../x"):
        assert not k.FEED_RE.match(bad), bad


def test_moodle_flatten_and_guards():
    from lmu_mail_mcp import moodle as m
    assert m._flatten({"courseids": [5, 6], "options": [{"name": "x", "value": True}], "skip": None}) == {
        "courseids[0]": 5, "courseids[1]": 6, "options[0][name]": "x", "options[0][value]": 1}
    assert m.READ_FN_RE.match("mod_quiz_get_quizzes_by_courses") and not m.BLOCKED_FN_RE.search("mod_quiz_get_quizzes_by_courses")
    for bad in ("core_enrol_get_enrolled_users", "core_user_get_users_by_field", "mod_assign_get_submissions"):
        assert m.BLOCKED_FN_RE.search(bad), bad
    assert not m.READ_FN_RE.match("mod_forum_add_discussion")


def test_student_filter():
    from lmu_mail_mcp.oc import filter_student_rows, OcError
    rows = "\n".join(f"1234567{i} {20 + i} {i % 5 + 1}" for i in range(9))
    text = "Ergebnisse X\nMatrikelnummer Punkte Note\n" + rows + "\n12594805 20 5 4 24 60% 25"
    out, info = filter_student_rows(text, "12594805")
    assert "12345670" not in out and ">>> 12594805 20 5" in out and info["other_students_removed"] == 9
    try:
        filter_student_rows(text, None)
        raise AssertionError("ohne Matrikelnummer haette gefiltert werden muessen")
    except OcError:
        pass


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok  ", name)
    print(f"{n}/{n} Tests bestanden")
