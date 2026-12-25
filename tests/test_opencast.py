"""Videos mit Anmeldung (opencast.py): Zugriff je Person, Laden durch den Server, Verarbeitung im Worker, Sichtbarkeit.
Alles offline: Opencast, Login und Downloads sind Attrappen, Datenbanken liegen in temporaeren Ordnern."""

import http.server
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lmu_mail_mcp import opencast as ocast  # noqa: E402
from lmu_mail_mcp import video as vd  # noqa: E402
from lmu_mail_mcp import video_worker as vw  # noqa: E402
from lmu_mail_mcp.config import Config  # noqa: E402
from lmu_mail_mcp.wissen import WissenDB  # noqa: E402
from test_video import FakeBackend, _slide_video  # noqa: E402

PUB = "11111111-1111-4111-8111-111111111111"
SEC = "22222222-2222-4222-8222-222222222222"
OTH = "33333333-3333-4333-8333-333333333333"
ANNA = SimpleNamespace(email="anna@example.org", login="anna", password="x", grant_id="g1")
BERT = SimpleNamespace(email="bert@example.org", login="bert", password="x", grant_id="g2")
ALLE = vd.LOGIN_PREFIX + vd.H5P_GROUP           # Videos aus Moodle-Lektionen: alle angemeldeten Personen
ROLES = {"anna": {"ROLE_STUD", "ROLE_ANONYMOUS"}, "bert": {"ROLE_ANONYMOUS"}}


def event(oc, roles, dur=6000):
    return {"__typename": "AuthorizedEvent", "id": "ev" + oc[:6], "opencastId": oc, "title": f"Vorlesung {oc[0]}",
            "creators": [], "created": "2020-04-23T04:38:00Z", "syncedData": {"duration": dur}, "readRoles": roles,
            "authorizedData": {"tracks": [{"uri": f"https://video.opencast.lmu.de/static/{oc}/p.mp4",
                                           "flavor": "presentation/delivery", "mimetype": "video/mp4",
                                           "resolution": [1280, 720]}]}}


EVENTS = {PUB: event(PUB, ["ROLE_ANONYMOUS", "ROLE_ADMIN"]), SEC: event(SEC, ["ROLE_STUD", "ROLE_ADMIN"]),
          OTH: event(OTH, ["ROLE_ANDERE"])}


class FakeOpencast(ocast.OpencastService):
    logins = 0
    expire = False

    def _login(self, ctx):
        FakeOpencast.logins += 1
        return SimpleNamespace(user=ctx.login)

    def _post(self, h, query, variables):
        if self.expire:
            FakeOpencast.expire = False
            return {"me": None}
        data = {"me": {"username": h.user}}
        if variables:
            data["t"] = [{"event": e, "jwt": "tok-" + e[:4]} for e in variables["events"]
                         if ROLES[h.user] & set(EVENTS[e]["readRoles"])]
            return data
        import re
        for alias, _fn, val in re.findall(r'(e\d+): (eventByOpencastId|eventById)\(id: "([^"]+)"\)', query):
            e = EVENTS.get(val) or next((x for x in EVENTS.values() if x["id"] == val), None)
            data[alias] = e if e and ROLES[h.user] & set(e["readRoles"]) else ({"__typename": "NotAllowed"} if e else None)
        return data


def test_access_and_groups():
    with tempfile.TemporaryDirectory() as tmp:
        db = vd.VideoDB(str(Path(tmp) / "v.db"))
        s = FakeOpencast(db, Path(tmp) / "eingang")
        for oc in (PUB, SEC, OTH):
            db.save_event({"status": "no_access", "oc_id": oc})
        res = s.check(ANNA, [("oc", PUB), ("oc", SEC), ("oc", OTH), ("key", SEC[:6]), ("key", OTH[:6])])
        assert res == {("oc", PUB): PUB, ("oc", SEC): SEC, ("oc", OTH): None, ("key", SEC[:6]): SEC,
                       ("key", OTH[:6]): None}, res
        assert db.video(PUB)["access"] == "ok" and db.video(PUB)["read_group"] is None
        assert db.video(SEC)["access"] == "login" and db.video(SEC)["status"] == "new"
        assert db.video(OTH)["access"] == "no_access"
        assert s.known(ANNA, SEC) is True and s.known(ANNA, OTH) is False and s.known(BERT, SEC) is None
        assert s.known(ANNA, "key:" + OTH[:6]) is False
        assert s.groups(ANNA) == [ALLE, vd.scope_of(db.video(SEC))] and s.groups(BERT) == [ALLE]
        # Bert darf nicht: bleibt fuer Anna trotzdem freigegeben
        assert s.check(BERT, [("oc", SEC)]) == {("oc", SEC): None}
        assert db.video(SEC)["access"] == "login" and s.known(BERT, SEC) is False
        # Abfrage ohne Anmeldung (Auffrischen) stuft das Video nicht zurueck
        db.save_event({"status": "no_access", "oc_id": SEC})
        assert db.video(SEC)["access"] == "login" and db.video(SEC)["status"] == "new"
        # abgelaufene Sitzung -> genau eine neue Anmeldung
        n = FakeOpencast.logins
        FakeOpencast.expire = True
        assert s.check(ANNA, [("oc", SEC)])[("oc", SEC)] == SEC and FakeOpencast.logins == n + 1
        # Zugriff laeuft ab
        db.x("UPDATE video_access SET checked=?", (time.time() - vd.ACCESS_MAX_AGE_S * 0.8,))
        assert s.due(ANNA) and s.groups(ANNA)
        db.x("UPDATE video_access SET checked=?", (time.time() - vd.ACCESS_MAX_AGE_S - 10,))
        assert s.known(ANNA, SEC) is None and s.groups(ANNA) == [ALLE]
        # E-Mail steht nicht im Klartext in der Datenbank
        assert not db.q("SELECT 1 FROM video_access WHERE user LIKE '%anna%'")


def test_schema_upgrade():
    """Vorhandene Datenbank ohne die neuen Spalten wird ergaenzt, Daten bleiben."""
    import sqlite3
    with tempfile.TemporaryDirectory() as tmp:
        p = str(Path(tmp) / "alt.db")
        c = sqlite3.connect(p)
        c.executescript(vd.SCHEMA)
        c.execute("INSERT INTO videos (oc_id, access, status) VALUES (?, 'ok', 'done')", (PUB,))
        c.commit()
        c.close()
        for _ in range(2):
            v = vd.VideoDB(p).video(PUB)
            assert v["status"] == "done" and v["read_group"] is None and v["local"] is None


def test_pick_fetch_tracks():
    def t(uri, fl, w, h):
        return {"uri": f"https://v/{uri}", "flavor": fl, "mimetype": "video/mp4", "resolution": [w, h]}
    one = [t("a.mp4", "presenter/delivery", 1280, 720), t("b.mp4", "presenter/delivery", 640, 360)]
    assert vd.pick_fetch_tracks(one) == ["https://v/a.mp4"]
    two = [t("k.mp4", "presenter/delivery", 640, 360), t("f.mp4", "presentation/delivery", 1280, 720)]
    assert sorted(vd.pick_fetch_tracks(two)) == ["https://v/f.mp4", "https://v/k.mp4"]
    assert vd.pick_fetch_tracks(two, slides=False) == ["https://v/k.mp4"]


def test_download_token_header():
    """Token geht mit, aber nicht an das Ziel einer Weiterleitung; je Versuch ein frisches."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            if self.path == "/um":
                self.send_response(302)
                self.send_header("Location", "/ziel")
                self.end_headers()
                return
            if self.path == "/zu":
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", "4")
            self.end_headers()
            self.wfile.write(b"abcd")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            n = []

            def tok():
                n.append(1)
                return {"Authorization": f"Bearer t{len(n)}"}
            assert vw.download(base + "/um", Path(tmp) / "x", headers=tok) == 4
            assert seen == [("/um", "Bearer t1"), ("/ziel", None)], seen
            try:
                vw.download(base + "/zu", Path(tmp) / "y", headers=tok, sleep=lambda s: None)
                raise AssertionError("403 muss scheitern")
            except vd.VideoError as ex:
                assert "nicht abrufbar" in str(ex)
    finally:
        srv.shutdown()


def _app(tmp: Path, video, oc, wissen, cfg):
    from lmu_mail_mcp.server import App
    app = App.__new__(App)
    app.cfg, app.video, app.opencast, app.wissen, app.medien = cfg, video, oc, wissen, None
    app._jobs, app._jobs_lock = set(), threading.Lock()
    app.store = SimpleNamespace(get_flag=lambda *a: None, set_flag=lambda *a: None)
    return app


def test_end_to_end():
    if not shutil.which("ffmpeg") or not shutil.which("tesseract"):
        print("  (ffmpeg/tesseract fehlt - uebersprungen)")
        return
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = _slide_video(tmp, ["Pharmakodynamik|Rezeptor und Agonist", "Dosis|Wirkungskurve Emax"])
        cfg = Config()
        cfg.video_db_path, cfg.video_work_dir = str(tmp / "video.db"), str(tmp / "work")
        cfg.video_slides_dir, cfg.video_inbox_dir = str(tmp / "folien"), str(tmp / "eingang")
        cfg.enable_media, cfg.enable_moodle, cfg.enable_oc = False, False, False
        wdb = WissenDB(str(tmp / "wissen.db"))
        svc = vd.VideoService(cfg.video_db_path, 0.5)
        oc = FakeOpencast(svc.db, cfg.video_inbox_dir, wissen=wdb)
        app = _app(tmp, svc, oc, wdb, cfg)
        for x in (SEC, OTH):
            svc.db.save_event({"status": "no_access", "oc_id": x})
        svc.db.save_course(5057, "Pharma", [
            {"cmid": i, "url": f"u{i}", "oc_id": x, "name": f"Vorlesung {i}", "section": 1, "section_name": "S",
             "topic": "", "kind": "url", "vocab": []} for i, x in ((1, SEC), (2, OTH))])
        rows, note = app._opencast_unlock(ANNA, 5057, svc.db.course_rows(5057))
        assert note is None and [r["access"] for r in rows] == ["login", "no_access"]
        assert app._video_allowed(ANNA, SEC) and not app._video_allowed(ANNA, OTH) and not app._video_allowed(BERT, SEC)
        assert svc.row_view(rows[0], app._row_allowed(ANNA, rows[0]))["transcript"] == "none"
        hidden = svc.row_view(rows[0], app._row_allowed(BERT, rows[0]))
        assert hidden["transcript"] == "no_access" and "title" not in hidden and "duration_min" not in hidden

        assert svc.db.enqueue(SEC, 10) == "queued"
        assert svc.db.claim_download(5) is None, "ohne geladene Datei darf der Worker nichts anfassen"
        assert not oc.pending(BERT) and [r["oc_id"] for r in oc.pending(ANNA)] == [SEC]
        orig, got = vw.download, []

        def fake(url, dest, headers=None, **kw):
            got.append((url, headers()))
            shutil.copy(src, dest)
            return dest.stat().st_size
        vw.download = fake
        try:
            assert oc.fetch_pending(ANNA) == 1
        finally:
            vw.download = orig
        assert len(got) == 1 and got[0][1] == {"Authorization": "Bearer tok-2222"}
        assert not oc.pending(ANNA) and len(list((tmp / "eingang").iterdir())) == 1

        w = vw.Worker(cfg, backend=FakeBackend(), wissen=wdb)
        vw.download = None                      # der Worker darf hier nichts selbst laden
        try:
            w.run(once=True)
        finally:
            vw.download = orig
        v = svc.db.video(SEC)
        assert v["status"] == "done" and v["local"] is None, dict(v)
        assert not list((tmp / "eingang").iterdir()) and not list((tmp / "work").glob("*.mp4"))
        sl = svc.db.slides(SEC)
        assert sl["status"] == "done" and len(json.loads(sl["items"])) == 2, dict(sl)

        # Suche: nur wer das Video sehen darf
        a, b = app._wissen_scopes(ANNA, [], kick=False), app._wissen_scopes(BERT, [], kick=False)
        assert wdb.search("Guten Morgen", a) and not wdb.search("Guten Morgen", b)
        hit = app._hit(wdb.search("Guten Morgen", a)[0])
        assert hit["source"] == "Video (Transkript)" and hit["full_transcript"] and hit["slides"]
        url = hit["url"]
        assert "Guten Morgen" in app.doc_live(ANNA, url, None, 5000)["text"]
        try:
            app.doc_live(BERT, url, None, 5000)
            raise AssertionError("Bert darf das nicht lesen")
        except PermissionError:
            pass
        # Video wird oeffentlich -> Transkript zieht in den allgemeinen Bereich um
        EVENTS[SEC]["readRoles"].append("ROLE_ANONYMOUS")
        try:
            oc.check(ANNA, [("oc", SEC)])
        finally:
            EVENTS[SEC]["readRoles"].remove("ROLE_ANONYMOUS")
        assert svc.db.video(SEC)["access"] == "ok" and wdb.search("Guten Morgen", b)


def test_h5p_video():
    """Video einer interaktiven Lektion: Oeffnen -> Laden mit Moodle-Sitzung -> Transkript fuer alle"""
    if not shutil.which("ffmpeg") or not shutil.which("tesseract"):
        print("  (ffmpeg/tesseract fehlt - uebersprungen)")
        return
    from lmu_mail_mcp import h5p
    url = f"{vd.MOODLE}/mod/hvp/view.php?id=168325"
    mp4 = f"{vd.MOODLE}/pluginfile.php/9/mod_hvp/content/7/videos/a.mp4"
    assert vd.h5p_cmid(url) == 168325 and vd.h5p_cmid(url + "&t=01m05s") == 168325 and vd.h5p_cmid(vd.TOBIRA) is None
    assert vd.link_at("h5p-168325", 65) == url + "&t=01m05s"
    assert vd.split_link(url + "&t=01m05s") == (url, "01m05s")
    assert vd.split_link(vd.link_at(SEC, 5)) == (vd.page_url(SEC), "05s") and vd.split_link(url) == (url, "")
    items = vd.discover([{"section": 1, "name": "S", "modules": [
        {"modname": "hvp", "id": 168325, "name": "21.2 Antibiotika", "url": url},
        {"modname": "hvp", "id": 5, "name": "Quiz"}]}])
    assert [(i["cmid"], i["kind"], i["url"]) for i in items][0] == (168325, "hvp", url)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = _slide_video(tmp, ["Antibiotika|Penicillin"], secs=4)
        cfg = Config()
        cfg.video_db_path, cfg.video_work_dir = str(tmp / "video.db"), str(tmp / "work")
        cfg.video_slides_dir, cfg.video_inbox_dir = str(tmp / "folien"), str(tmp / "eingang")
        cfg.enable_media, cfg.enable_moodle, cfg.enable_oc = False, False, False
        wdb = WissenDB(str(tmp / "wissen.db"))
        svc = vd.VideoService(cfg.video_db_path, 0.5)
        opened = []

        def fetch(web, ctx, u, with_images=True):
            opened.append(u)
            return {"title": "x", "videos": [mp4, "https://youtu.be/abc"] if "168325" in u else [], "text": "", "images": []}
        web = SimpleNamespace(base=vd.MOODLE, forget=lambda ctx: opened.append("abgemeldet"),
                              file_headers=lambda ctx, u: {"Cookie": f"s={ctx.login}"})
        oc = FakeOpencast(svc.db, cfg.video_inbox_dir, wissen=wdb, web=web)
        app = _app(tmp, svc, oc, wdb, cfg)
        for it in items:
            it["oc_id"] = svc.resolve_many([it["url"]])[it["url"]]
        svc.db.save_course(5057, "Pharma", items)
        assert not opened, "Auflisten oeffnet keine Lektion"
        rows = svc.db.course_rows(5057)
        assert svc.row_view(rows[0])["transcript"] == "none" and "Noch nicht" in svc.row_view(rows[0])["note"]
        orig_fetch, h5p.fetch = h5p.fetch, fetch
        orig = vw.download
        try:
            assert app._video_lookup(ANNA, None, url) == "h5p-168325" and opened == [url]
            assert app._video_lookup(BERT, 168325, None) == "h5p-168325" and len(opened) == 1
            from mcp.server.mcpserver.exceptions import ToolError
            try:
                app._video_lookup(ANNA, 5, None)
                raise AssertionError("Quiz ohne Video")
            except ToolError as ex:
                assert "kein abrufbares Video" in str(ex)
            assert "kein abrufbares" not in json.dumps(svc.row_view(svc.db.course_rows(5057)[0]))
            svc.db.enqueue("h5p-168325", 10)
            assert not oc.pending(BERT) and oc.due(ANNA) == []
            got = []

            def seite(u, dest, headers=None, **kw):
                dest.write_text("<html>Login</html>")
            vw.download = seite                       # abgelaufene Sitzung -> Anmeldeseite statt Video
            assert oc.fetch_pending(ANNA) == 0 and opened[-1] == "abgemeldet"
            assert svc.db.video("h5p-168325")["status"] == "queued" and not list((tmp / "eingang").iterdir())
            svc.db.x("UPDATE videos SET next_try=NULL")

            def ok(u, dest, headers=None, **kw):
                got.append((u, headers()))
                shutil.copy(src, dest)
            vw.download = ok
            assert oc.fetch_pending(ANNA) == 1 and got == [(mp4, {"Cookie": "s=anna"})]
            assert 3000 < svc.db.video("h5p-168325")["duration_ms"] < 6000
            vw.download = None
            vw.Worker(cfg, backend=FakeBackend(), wissen=wdb).run(once=True)
        finally:
            h5p.fetch, vw.download = orig_fetch, orig
        assert svc.db.video("h5p-168325")["status"] == "done" and app._video_allowed(BERT, "h5p-168325")
        hits = wdb.search("Guten Morgen", app._wissen_scopes(BERT, [], kick=False))
        hit = app._hit(hits[0])
        assert hit["full_transcript"]["args"]["url"] == url and hit["slides"]["args"] == {"url": url, "at": "00s"}, hit
        n = len(wdb.db.execute("SELECT 1 FROM docs").fetchall())
        vd.index_video(wdb, svc.db, "h5p-168325")
        assert len(wdb.db.execute("SELECT 1 FROM docs").fetchall()) == n
        vd.drop_transcript_index(wdb, "h5p-168325")
        assert not wdb.db.execute("SELECT 1 FROM docs WHERE source='video'").fetchall()


def test_fetch_limits_and_errors():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        db = vd.VideoDB(str(tmp / "v.db"))
        s = FakeOpencast(db, tmp / "eingang", max_bytes=10)
        s.check(ANNA, [("oc", SEC)])
        db.enqueue(SEC)
        orig = vw.download

        def bad(url, dest, headers=None, **kw):
            dest.write_bytes(b"halb")
            raise vd.VideoError("Verbindung abgebrochen")
        vw.download = bad
        try:
            assert s.fetch_pending(ANNA) == 0
        finally:
            vw.download = orig
        v = db.video(SEC)
        assert v["status"] == "queued" and v["next_try"] and not list((tmp / "eingang").iterdir()), dict(v)
        db.x("UPDATE videos SET next_try=NULL")
        (tmp / "eingang" / "gross.mp4").write_bytes(b"x" * 50)          # Eingang voll -> nichts laden, nichts verlieren
        assert s.fetch_pending(ANNA) == 0 and db.video(SEC)["status"] == "queued"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and fn.__module__ == "__main__":
            fn()
            print("ok", name)
