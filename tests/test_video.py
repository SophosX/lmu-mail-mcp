"""Offline-Tests fuer Video-Transkripte (kein Netz noetig; ffmpeg wird fuer zwei Tests gebraucht).

Ausfuehren:  /opt/lmu-mail-mcp/venv/bin/python /opt/lmu-mail-mcp/tests/test_video.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lmu_mail_mcp import video as vd  # noqa: E402
from lmu_mail_mcp import video_worker as vw  # noqa: E402
from lmu_mail_mcp.config import Config  # noqa: E402
from lmu_mail_mcp.wissen import WissenDB  # noqa: E402

UUID = "6f0ad42d-d39b-4908-b6da-1742433c020a"
B = "https://www.med.moodle.elearning.lmu.de"


def test_parse_ref():
    assert vd.parse_ref(f"https://opencast.lmu.de/!v/:{UUID}") == ("oc", UUID)
    assert vd.parse_ref("https://opencast.lmu.de/!v/L2q4VRadq6V") == ("key", "L2q4VRadq6V")
    assert vd.parse_ref("https://opencast.lmu.de/!v/MO0Ff-1xppN?t=10s") == ("key", "MO0Ff-1xppN")
    assert vd.parse_ref("https://opencast.lmu.de/lehre/neuro/v/MO0Ff-1xppN") == ("key", "MO0Ff-1xppN")
    assert vd.parse_ref("https://cast.itunes.uni-muenchen.de/clips/LFQVD89qSN/vod/online.html") == ("cast", "LFQVD89qSN")
    assert vd.parse_ref("https://cast.itunes.uni-muenchen.de/vod/clips/3H23OYqsdK/mobile.mp4") == ("cast", "3H23OYqsdK")
    assert vd.parse_ref(f"https://video.opencast.lmu.de/static/lmu/engage-player/{UUID}/x/presenter.mp4") == ("oc", UUID)
    assert vd.parse_ref("https://www.amboss.com/de/dozentensitzung/HlJKy8c") is None
    assert vd.parse_ref("https://opencast.lmu.de/!v/:keine-uuid") is None
    assert vd.parse_ref(UUID.upper()) == ("oc", UUID)


def test_links_in_label():
    h = ('<p><a href="https://cast.itunes.uni-muenchen.de/vod/clips/3H23OYqsdK/mobile.mp4" target="_blank">x</a>'
         '<a href="https://cast.itunes.uni-muenchen.de/clips/6imgO0DBgz/vod/online.html">y</a> '
         'siehe https://opencast.lmu.de/!v/L2q4VRadq6V. und https://www.amboss.com/a</p>')
    assert vd.links_in(h) == ["https://cast.itunes.uni-muenchen.de/vod/clips/3H23OYqsdK/mobile.mp4",
                              "https://cast.itunes.uni-muenchen.de/clips/6imgO0DBgz/vod/online.html",
                              "https://opencast.lmu.de/!v/L2q4VRadq6V"]


def _mod(cmid, modname, name, url=None, ext=None, desc=None):
    m = {"id": cmid, "modname": modname, "name": name, "uservisible": True}
    if modname in ("resource", "folder", "url"):
        m["url"] = f"{B}/mod/{modname}/view.php?id={cmid}"
    if ext:
        m["contents"] = [{"type": "url", "filename": name, "fileurl": ext}]
    if desc:
        m["description"] = desc
    return m


SECTIONS = [
    {"section": 0, "name": "Allgemeines", "modules": [_mod(1, "resource", "Kontaktdaten")]},
    {"section": 4, "name": "Lehrmaterial", "modules": [
        _mod(10, "label", "Schlaganfall", desc="<h3>Schlaganfall</h3>"),
        _mod(11, "label", "vorbereitender Podcast Schlaganfall\n\n\nDauer: 09...",
             desc='<p>Podcast <a href="https://cast.itunes.uni-muenchen.de/vod/clips/3H23OYqsdK/mobile.mp4">x</a> '
                  + "Langer Text " * 20 + "</p>"),
        _mod(12, "url", "Vorlesung 1.1 Schlaganfall: Videodatei",
             ext="https://cast.itunes.uni-muenchen.de/clips/8vKzin2vyl/vod/online.html"),
        _mod(13, "resource", "Folien Vorlesung"),
        _mod(14, "url", "Seminar 1.1 Schlaganfall: Videodatei", ext="https://opencast.lmu.de/!v/MO0Ff-1xppN"),
        _mod(15, "resource", "Folien Seminar"),
        _mod(16, "url", "Schlaganfall Examensfragen", ext="https://www.amboss.com/de/dozentensitzung/x"),
        _mod(20, "label", "Neurochirurgie", desc="<h3>Neurochirurgie</h3>"),
        _mod(21, "url", "Vorlesung NCH Tumore", ext="https://cast.itunes.uni-muenchen.de/clips/HyvdhYSgmc/vod/online.html"),
        _mod(22, "url", "Seminar NCH SAB", ext="https://cast.itunes.uni-muenchen.de/clips/cKwXZSc2oo/vod/online.html"),
        _mod(30, "label", "Hirntod", desc="<h3>Hirntod</h3>"),
        _mod(31, "url", "Vorlesung Hirntod", ext="https://cast.itunes.uni-muenchen.de/clips/LFQVD89qSN/vod/online.html"),
        _mod(32, "folder", "Literatur Hirntod"),
        {"id": 33, "modname": "url", "name": "versteckt", "uservisible": False,
         "contents": [{"type": "url", "fileurl": "https://opencast.lmu.de/!v/HIDDEN123"}]},
    ]},
]


def test_discover():
    items = vd.discover(SECTIONS)
    by = {(i["cmid"], i["url"].rsplit("/", 3)[-3] if "clips" in i["url"] else i["url"][-11:]): i for i in items}
    names = [i["name"] for i in items]
    assert names == ["vorbereitender Podcast Schlaganfall", "Vorlesung 1.1 Schlaganfall: Videodatei",
                     "Seminar 1.1 Schlaganfall: Videodatei", "Vorlesung NCH Tumore", "Seminar NCH SAB",
                     "Vorlesung Hirntod"], names
    f = lambda cmid: next(i for i in items if i["cmid"] == cmid)  # noqa: E731
    # Podcast + Vorlesung bekommen die Vorlesungsfolien, das Seminar die Seminarfolien
    assert f(11)["vocab"] == [f"{B}/mod/resource/view.php?id=13"]
    assert f(12)["vocab"] == [f"{B}/mod/resource/view.php?id=13"]
    assert f(14)["vocab"] == [f"{B}/mod/resource/view.php?id=15"]
    assert f(21)["vocab"] == [] and f(21)["topic"] == "Neurochirurgie"
    assert f(31)["vocab"] == [f"{B}/mod/folder/view.php?id=32"] and f(31)["topic"] == "Hirntod"
    assert f(11)["kind"] == "label" and f(12)["section"] == 4 and f(12)["section_name"] == "Lehrmaterial"
    assert not any("HIDDEN" in i["url"] for i in items)
    assert by  # nur Bau-Check


def test_pick_tracks():
    tracks = [
        {"uri": "https://v/a/presentation.mp4", "flavor": "presentation/delivery", "mimetype": "video/mp4",
         "resolution": [854, 480]},
        {"uri": "https://v/b/presenter.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4",
         "resolution": [1280, 800]},
        {"uri": "https://v/c/presenter.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4",
         "resolution": [854, 534]},
        {"uri": "https://v/d/x.m3u8", "flavor": "presenter/hls", "mimetype": "application/x-mpegURL"},
    ]
    assert vd.pick_tracks(tracks) == ["https://v/c/presenter.mp4", "https://v/b/presenter.mp4",
                                      "https://v/a/presentation.mp4"]
    assert vd.pick_tracks(tracks + [{"uri": "https://v/e/a.m4a", "flavor": "presenter/audio",
                                     "mimetype": "audio/mp4"}])[0] == "https://v/e/a.m4a"
    assert vd.pick_tracks([]) == []


def test_formats():
    assert vd.tobira_t(5) == "05s" and vd.tobira_t(330) == "05m30s" and vd.tobira_t(3723) == "01h02m03s"
    assert vd.link_at(UUID, 330) == f"https://opencast.lmu.de/!v/:{UUID}?t=05m30s"
    assert vd.mmss(75) == "01:15" and vd.mmss(3725) == "1:02:05"
    assert vd.vtt_ts(3725.5) == "01:02:05.500"
    segs = [[0.0, 4.0, "Grüß Gott."], [4.2, 9.0, "Heute geht es um den Hirntod."], [15.0, 20.0, "Neuer Absatz."]]
    assert vd.as_text(segs) == "[00:00] Grüß Gott. Heute geht es um den Hirntod.\n\n[00:15] Neuer Absatz."
    v = vd.as_vtt(segs)
    assert v.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:04.000\nGrüß Gott.\n") and "\n3\n00:00:15.000" in v
    hits = vd.search_segments(segs, "hirntod", UUID)
    assert len(hits) == 1 and hits[0]["at"] == "00:04" and "?t=01s" in hits[0]["link"]
    assert vd.search_segments(segs, "Gruss gott", UUID)[0]["at"] == "00:00"     # Umlaute/ss egal
    assert vd.search_segments(segs, "nichtda", UUID) == []
    long = [[i * 10.0, i * 10.0 + 9, f"Satz {i} " + "x" * 50] for i in range(60)]
    ch = vd.index_chunks(long)
    assert len(ch) >= 4 and ch[0][0] == 0 and all(c[1] - c[0] <= 160 for c in ch)
    assert vd.lecturer_guess("M4 Neurologie Vorlesung V7.1 Hirntod PD Dr Förderreuther 31_03_2020.mp4") == \
        "PD Dr Förderreuther"
    assert vd.lecturer_guess("x", "NCH VL 9.1 Spinale NCH (PD Dr. Trabold)") == "PD Dr. Trabold"
    assert vd.recorded_date("Hirntod 31_03_2020.mp4", "2020-04-23T04:38:00Z") == "2020-03-31"
    assert vd.recorded_date("ohne Datum", "2026-10-12T14:59:38Z") == "2026-10-12"
    assert vd.clean_title("M4_Neuro_V7.1.mp4") == "M4 Neuro V7.1"


def test_vocab():
    slides = ("Ischämischer Schlaganfall\nThrombektomie bei Verschluss der A. cerebri media\nNIHSS NIHSS Lyse "
              "Thrombektomie rt-PA\nPatienten Therapie Diagnostik\nPenumbra Penumbra Penumbra Hemiparese "
              "Aphasie Aphasie\nCT-Angiographie CT-Angiographie\nZusammenfassung der Vorlesung")
    terms = vd.vocab_terms([slides], exclude="Schlaganfall Vorlesung")
    low = [t.lower() for t in terms]
    assert "penumbra" in low and "thrombektomie" in low and "NIHSS" in terms and "CT-Angiographie" in terms
    assert "patienten" not in low and "therapie" not in low and "schlaganfall" not in low
    assert "zusammenfassung" not in low
    init, hot = vd.build_prompts(course="Neurologie M4", topic="Schlaganfall", name="Vorlesung 1.1 Schlaganfall",
                                 title="Schlaganfall_2026.mp4", terms=terms + ["X" * 30] * 20)
    assert len(hot) <= 220 and init.startswith("Vorlesung 1.1 Schlaganfall – Schlaganfall 2026. Kurs: Neurologie M4.")
    assert "Fachbegriffe:" in init and len(init) <= 700


def _db(tmp):
    db = vd.VideoDB(str(Path(tmp) / "video.db"))
    for i, (oc, dur) in enumerate([("a" * 8 + UUID[8:], 600_000), ("b" * 8 + UUID[8:], 1_200_000),
                                   ("c" * 8 + UUID[8:], 300_000)]):
        db.save_event({"status": "ok", "oc_id": oc, "title": f"Video {i}", "duration_ms": dur, "creators": [],
                       "tracks": [{"uri": f"https://v/{i}.mp4", "flavor": "presenter/delivery"}]})
    return db


def test_queue():
    with tempfile.TemporaryDirectory() as tmp:
        db = _db(tmp)
        a, b, c = ("a" * 8 + UUID[8:], "b" * 8 + UUID[8:], "c" * 8 + UUID[8:])
        assert db.enqueue(a) == "queued" and db.enqueue(b) == "queued"
        time.sleep(0.01)
        assert db.enqueue(c, priority=10) == "queued"           # Einzelanfrage springt vor
        assert db.enqueue(a) == "queued" and db.video(a)["requests"] == 2   # nicht doppelt
        order = [r["oc_id"] for r in db.queue_order()]
        assert order == [c, a, b]
        e = db.eta(b, 0.5)
        assert e["queue_position"] == 2 and 15 <= e["eta_minutes"] <= 20       # (5+10+20 min) * 0.5 + Zuschlag
        r1 = db.claim_download(2)
        r2 = db.claim_download(2)
        assert (r1["oc_id"], r2["oc_id"]) == (c, a) and db.claim_download(2) is None   # hoechstens 2 vorbereitet
        db.set_phase(c, "ready", audio_path="/x.wav")
        rr = db.claim_ready()
        assert rr["oc_id"] == c and db.video(c)["phase"] == "transcribe"
        assert db.claim_download(2)["oc_id"] == b                 # Platz frei, sobald c transkribiert wird
        # Fehler: Wiederholung mit Backoff, dann endgueltig
        assert db.fail(a, "Netz weg") == "queued" and db.video(a)["next_try"] > time.time() + 200
        assert db.claim_download(5) is None                        # wartet den Backoff ab
        assert db.fail(a, "Netz weg") == "queued" and db.fail(a, "Netz weg") == "failed"
        assert db.enqueue(a, retry_failed=False) == "failed" and db.enqueue(a) == "queued"
        assert db.video(a)["attempts"] == 0
        # Neustart: laufende zurueck in die Warteschlange
        assert db.reset_running() == 2 and {r["status"] for r in db.queue_order()} == {"queued"}
        # Ergebnis speichern -> done, kein zweites Mal
        segs = [[0.0, 3.0, "Hallo"], [3.0, 6.0, "Welt"]]
        db.save_transcript(c, segments=segs, backend="local", model="m", duration_s=6, wall_s=3, cost_usd=0,
                           prompt="p", hotwords="h", meta={})
        assert db.video(c)["status"] == "done" and db.enqueue(c, priority=10) == "done"
        t = db.transcript(c)
        assert t["rtf"] == 0.5 and t["text"] == "[00:00] Hallo Welt" and json.loads(t["segments"]) == segs
        assert db.avg_rtf(0.4) == 0.5
        # zu lange Videos werden nicht eingereiht
        db.save_event({"status": "ok", "oc_id": "d" * 8 + UUID[8:], "title": "lang", "duration_ms": 5 * 3600 * 1000})
        assert db.enqueue("d" * 8 + UUID[8:]) == "failed"
        # kein Zugriff
        db.save_event({"status": "no_access", "oc_id": "e" * 8 + UUID[8:]})
        assert db.enqueue("e" * 8 + UUID[8:]) == "no_access"
        st = db.stats()
        assert st["transcripts"] == 1 and st["by_status"]["done"] == 1


def test_service_and_index():
    with tempfile.TemporaryDirectory() as tmp:
        svc = vd.VideoService(str(Path(tmp) / "video.db"), 0.4)
        calls = {"resolve": 0, "fetch": 0}
        orig_resolve, orig_fetch = vd.resolve_ref, vd.fetch_event

        def fake_resolve(url):
            calls["resolve"] += 1
            code = vd.parse_ref(url)[1]
            if code == "cKwXZSc2oo":
                raise vd.VideoError("Dieses LMUcast-Video gibt es nicht (mehr).")
            return ("oc", (code.lower() + "0" * 8)[:8] + UUID[8:]) if vd.parse_ref(url)[0] == "cast" else ("key", code)

        def fake_fetch(ref):
            calls["fetch"] += 1
            if ref[0] == "key":
                return {"status": "ok", "oc_id": "f" * 8 + UUID[8:], "title": "Seminar 2026", "duration_ms": 60000,
                        "creators": ["Prof. X"], "created": "2026-10-01T10:00:00Z", "tracks": []}
            return {"status": "ok", "oc_id": ref[1], "title": f"Titel {ref[1][:4]} PD Dr Muster 31_03_2020.mp4",
                    "duration_ms": 2_684_760, "creators": [], "created": "2020-04-23T04:38:00Z", "tracks": []}
        vd.resolve_ref, vd.fetch_event = fake_resolve, fake_fetch
        try:
            rows = svc.refresh_course(7382, "Neuro M4", SECTIONS)
            n_res = calls["resolve"]
            rows2 = svc.refresh_course(7382, "Neuro M4", SECTIONS)      # zweiter Aufruf: alles aus dem Speicher
            assert calls["resolve"] == n_res
        finally:
            vd.resolve_ref, vd.fetch_event = orig_resolve, orig_fetch
        assert len(rows) == len(rows2) == 6
        views = [svc.row_view(r) for r in rows2]
        sab = next(v for v in views if v["name"] == "Seminar NCH SAB")
        assert sab["transcript"] == "unavailable" and "video_page" not in sab
        ht = next(v for v in views if v["name"] == "Vorlesung Hirntod")
        assert ht["duration_min"] == 44.7 and ht["lecturer"] == "PD Dr Muster" and ht["recorded"] == "2020-03-31"
        assert ht["transcript"] == "none" and ht["cmid"] == 31
        sem = next(v for v in views if v["name"].startswith("Seminar 1.1"))
        assert sem["lecturer"] == "Prof. X"
        oc = next(r["oc_id"] for r in rows2 if r["name"] == "Vorlesung Hirntod")
        assert svc.db.links_by_cmid(31)[0]["oc_id"] == oc
        assert json.loads(svc.db.links_for(oc)[0]["vocab"]) == [f"{B}/mod/folder/view.php?id=32"]
        assert svc.db.enqueue(oc, 10) == "queued"
        st = svc.status_view(oc)
        assert st["status"] == "queued" and st["queue_position"] == 0
        # Transkript + Ausgabe
        segs = [[float(i * 20), float(i * 20 + 18), f"Abschnitt {i} über den Apnoe-Test und die Hirnstammreflexe bei der Diagnostik"] for i in range(30)]
        svc.db.save_transcript(oc, segments=segs, backend="local", model="large-v3-turbo", duration_s=600,
                               wall_s=230, cost_usd=0, prompt="p", hotwords="", meta={})
        res = svc.transcript_view(oc, "text", None, 1000, 0)
        assert res["status"] == "done" and res["text_truncated"] and res["next_offset"] == 1000
        assert res["moodle"][0]["cmid"] == 31 and res["lecturer"] == "PD Dr Muster"
        res2 = svc.transcript_view(oc, "segments", None, 500, 5)
        assert res2["segments"][0]["i"] == 5 and res2["next_offset"] > 5
        res3 = svc.transcript_view(oc, "text", "apnoe test", 1000, 0)
        assert res3["match_count"] >= 10 and res3["matches"][0]["link"].startswith(vd.page_url(oc) + "?t=")
        # Wissensbasis: Abschnitte mit Zeitstempel; erneutes Indexieren raeumt alte weg
        w = WissenDB(str(Path(tmp) / "wissen.db"))
        n = vd.index_transcript(w, oc, segs, course="Neuro M4", name="Vorlesung Hirntod", title="Hirntod.mp4",
                                recorded="2020-03-31")
        assert n >= 3
        hits = w.search("Hirnstammreflexe", [vd.SCOPE])
        assert hits and hits[0]["url"].startswith(vd.page_url(oc) + "?t=") and hits[0]["kind"] == "video"
        assert hits[0]["title"].startswith("Neuro M4 › Vorlesung Hirntod › Video ")
        assert not w.search("Hirnstammreflexe", ["public"])
        n2 = vd.index_transcript(w, oc, segs[:5], course="Neuro M4", name="Vorlesung Hirntod", title="Hirntod.mp4",
                                 recorded="")
        left = w.db.execute("SELECT COUNT(*) FROM docs WHERE source='video'").fetchone()[0]
        assert n2 == left == 1
        assert vd.vocab_texts(w, ["https://nicht/da"]) == []


def _sine_wav(path: Path, seconds: float) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f=440:d={seconds}",
                    "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(path)], check=True)


def test_split_points():
    import numpy as np
    from lmu_mail_mcp import video_worker as vw
    sr = 16000
    rng = np.random.default_rng(1)
    audio = (rng.standard_normal(100 * sr) * 0.3).astype(np.float32)
    for q in (25, 52, 80):                                # Sprechpausen
        audio[q * sr: q * sr + sr] = 0
    cuts = vw.split_points(audio, sr, chunk_s=30, search_s=10)
    assert cuts[0] == 0 and cuts[-1] == len(audio)
    assert all(0 < b - a <= 30 * sr for a, b in zip(cuts, cuts[1:]))
    assert [round(c / sr) for c in cuts[1:-1]] == [25, 52, 80] or all(
        any(q * sr <= c <= q * sr + sr for q in (25, 52, 80)) for c in cuts[1:-1])
    assert vw.split_points(audio[: 20 * sr], sr, chunk_s=30) == [0, 20 * sr]


def test_openai_chunks():
    if not shutil.which("ffmpeg"):
        print("  (ffmpeg fehlt - uebersprungen)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        _sine_wav(wav, 25)
        sent = []

        def post(mp3, fields):
            sent.append((len(mp3), dict(fields)))
            return {"segments": [{"start": 0.5, "end": 4.0, "text": f" Teil {len(sent)}"},
                                 {"start": 4.0, "end": 9.5, "text": " "}]}
        cfg = Config()
        cfg.video_openai_model = "whisper-1"
        be = vw.OpenAIBackend(cfg, key="test", post=post)
        be.chunk_s = 10                                             # klein fuer den Test
        prog = []
        segs, cost = be.transcribe(wav, "Kurs: Neuro.", "Penumbra, NIHSS", 25.0, prog.append)
        assert [s[2] for s in segs] == ["Teil 1", "Teil 2", "Teil 3"]
        assert [s[0] for s in segs] == [0.5, 10.5, 20.5] and segs[2][1] == 24.0
        assert all(f["response_format"] == "verbose_json" and f["language"] == "de" for _n, f in sent)
        assert "NIHSS" in sent[0][1]["prompt"] and all(n > 1000 for n, _f in sent)
        assert abs(cost - 25 / 60 * 0.006) < 1e-4 and prog[-1] == 1.0


class FakeBackend:
    name, model_name = "fake", "fake-1"

    def __init__(self):
        self.calls = []

    def idle(self):
        pass

    def transcribe(self, wav, prompt, hotwords, duration, progress):
        self.calls.append((prompt, hotwords, round(duration)))
        progress(0.5)
        return [[0.0, 2.0, "Guten Morgen"], [2.5, 4.0, "zur Vorlesung"]], 0.0


def test_worker_end_to_end():
    if not shutil.which("ffmpeg"):
        print("  (ffmpeg fehlt - uebersprungen)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "src.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=6", "-f", "lavfi",
                        "-i", "color=c=black:s=64x64:d=6", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)],
                       check=True)
        silent = tmp / "silent.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=2",
                        "-c:v", "libx264", str(silent)], check=True)
        cfg = Config()
        cfg.video_db_path, cfg.video_work_dir = str(tmp / "video.db"), str(tmp / "work")
        cfg.enable_slides, cfg.enable_media = False, False          # Folien: eigener Test
        w_db = WissenDB(str(tmp / "wissen.db"))
        w_db.upsert(url=f"{B}/mod/folder/view.php?id=32", scope="moodle:7382", source="moodle:7382", title="Lit",
                    text="Hirntoddiagnostik Apnoetest Apnoetest Hirnstammareflexie Hirnstammareflexie", kind="moodle")
        be = FakeBackend()
        w = vw.Worker(cfg, backend=be, wissen=w_db)
        oc = UUID
        w.db.save_event({"status": "ok", "oc_id": oc, "title": "Hirntod PD Dr Muster 31_03_2020.mp4",
                         "duration_ms": 6000, "creators": [], "created": "2020-04-23T04:38:00Z",
                         "tracks": [{"uri": "https://v/stumm.mp4", "flavor": "presentation/delivery",
                                     "resolution": [64, 64]},
                                    {"uri": "https://v/ton.mp4", "flavor": "presenter/delivery",
                                     "resolution": [640, 360]}]})
        w.db.save_course(7382, "Neuro M4", [{"cmid": 31, "url": "u", "oc_id": oc, "name": "Vorlesung Hirntod",
                                             "section": 4, "section_name": "Lehrmaterial", "topic": "Hirntod",
                                             "kind": "url", "vocab": [f"{B}/mod/folder/view.php?id=32"]}])
        orig = vw.download
        got = []

        def fake_download(url, dest, **kw):
            got.append(url)
            shutil.copy(silent if "stumm" in url else src, dest)
            return dest.stat().st_size
        vw.download = fake_download
        try:
            w.db.enqueue(oc, 10)
            w.run(once=True)
        finally:
            vw.download = orig
        v = w.db.video(oc)
        assert v["status"] == "done", dict(v)
        # pick_tracks: presenter zuerst (hat Ton) -> stumme Spur gar nicht noetig
        assert got == ["https://v/ton.mp4"]
        prompt, hot, dur = be.calls[0]
        assert dur == 6 and "Vorlesung Hirntod" in prompt and "Kurs: Neuro M4." in prompt
        assert "Apnoetest" in hot and "Hirnstammareflexie" in hot
        t = w.db.transcript(oc)
        meta = json.loads(t["meta"])
        assert meta["lecturer"] == "PD Dr Muster" and meta["recorded"] == "2020-03-31" and meta["model"] == "fake-1"
        assert w_db.search("Guten Morgen", [vd.SCOPE])
        assert not list((tmp / "work").glob("*.wav")) and not list((tmp / "work").glob("*.mp4"))
        # Spur ohne Ton wird uebersprungen
        oc2 = "a" * 8 + UUID[8:]
        w.db.save_event({"status": "ok", "oc_id": oc2, "title": "x", "duration_ms": 6000,
                         "tracks": [{"uri": "https://v/stumm.mp4", "flavor": "presenter/delivery"},
                                    {"uri": "https://v/ton2.mp4", "flavor": "presentation/delivery"}]})
        w.stop.clear()
        got.clear()
        vw.download = fake_download
        try:
            w.db.enqueue(oc2)
            w.run(once=True)
        finally:
            vw.download = orig
        assert got == ["https://v/stumm.mp4", "https://v/ton2.mp4"] and w.db.video(oc2)["status"] == "done"
        # keine Spur -> endgueltig fehlgeschlagen (ohne Netz: Auffrischen schlaegt fehl -> Fehler wird gemeldet)
        oc3 = "b" * 8 + UUID[8:]
        w.db.save_event({"status": "ok", "oc_id": oc3, "title": "y", "duration_ms": 6000, "tracks": []})
        orig_fetch = vd.fetch_event
        vd.fetch_event = lambda ref: {"status": "ok", "oc_id": ref[1], "title": "y", "duration_ms": 6000, "tracks": []}
        w.stop.clear()
        try:
            w.db.enqueue(oc3)
            w.run(once=True)
        finally:
            vd.fetch_event = orig_fetch
        v3 = w.db.video(oc3)
        assert v3["status"] == "failed" and "Keine herunterladbare" in v3["error"]


def _slide_video(tmp: Path, texts: list[str], secs: int = 5, cam: bool = True) -> Path:
    """Testvideo: je Folie ein Bild mit Text, unten rechts ein bewegtes Kamerafeld."""
    from PIL import Image, ImageDraw
    frames = tmp / "frames"
    frames.mkdir()
    k = 0
    for i, t in enumerate(texts):
        for sec in range(secs):
            im = Image.new("RGB", (1280, 720), "white")
            d = ImageDraw.Draw(im)
            d.rectangle([60, 40, 1220, 140], fill=(0, 120, 60))
            d.text((80, 60), t.split("|")[0], fill="white", font_size=56)
            for j, line in enumerate(t.split("|")[1:]):
                d.text((90, 200 + 70 * j), line, fill="black", font_size=48)
            if cam:     # "Kamera": wechselnde Helligkeit/Position jede Sekunde
                x = 1000 + (sec * 37 + i * 11) % 80
                d.rectangle([980, 520, 1270, 715], fill=(40 + (sec * 53) % 200, 90, 160))
                d.ellipse([x, 560, x + 120, 700], fill=(220, 180, 150))
            im.save(frames / f"{k:04d}.png")
            k += 1
    out = tmp / "folien.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", "1", "-i", str(frames / "%04d.png"),
                    "-f", "lavfi", "-i", f"sine=f=300:d={k}", "-shortest", "-r", "5", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)
    return out


def test_slides_detect():
    if not shutil.which("ffmpeg") or not shutil.which("tesseract"):
        print("  (ffmpeg/tesseract fehlt - uebersprungen)")
        return
    from lmu_mail_mcp import medien as md
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        texts = ["Hirntod Diagnostik|Koma und Areflexie", "Hirntod Diagnostik|Koma und Areflexie|Apnoetest",
                 "Zusatzdiagnostik|EEG Nulllinie|Perfusion", "Hirntod Diagnostik|Koma und Areflexie|Apnoetest"]
        video = _slide_video(tmp, texts)
        res = md.extract_slides(video, tmp / "out")
        sl = res["slides"]
        # Aufbau (1 -> 2) zusammengefasst, Folie 4 = Folie 2 (zurueckgeblaettert) -> 2 Folien, die erste zweimal gezeigt
        assert len(sl) == 2, [(x["n"], x["times"], x["text"]) for x in sl]
        assert "Apnoetest" in sl[0]["text"] and "EEG" in sl[1]["text"]
        assert len(sl[0]["times"]) == 2 and sl[0]["start"] < 2
        assert (tmp / "out" / sl[0]["img"]).exists() and sl[0]["w"] == 1280
        assert md.slide_at(sl, 12)["n"] == 2 and md.slide_at(sl, 17)["n"] == 1
        txt = md.slides_text_for(sl, 0, 10)
        assert "[Folie 1, 00:00]" in txt and "EEG" not in txt


def test_worker_slides_backlog():
    if not shutil.which("ffmpeg") or not shutil.which("tesseract"):
        print("  (ffmpeg/tesseract fehlt - uebersprungen)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        video = _slide_video(tmp, ["Schlaganfall|Lyse bis 4,5 h", "Thrombektomie|bis 24 h"], secs=6)
        cfg = Config()
        cfg.video_db_path, cfg.video_work_dir = str(tmp / "video.db"), str(tmp / "work")
        cfg.video_slides_dir, cfg.enable_media = str(tmp / "folien"), False
        w_db = WissenDB(str(tmp / "wissen.db"))
        w = vw.Worker(cfg, backend=FakeBackend(), wissen=w_db)
        oc = UUID
        w.db.save_event({"status": "ok", "oc_id": oc, "title": "Schlaganfall", "duration_ms": 12000,
                         "tracks": [{"uri": "https://v/klein.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4",
                                     "resolution": [640, 360]},
                                    {"uri": "https://v/gross.mp4", "flavor": "presenter/delivery",
                                     "mimetype": "video/mp4", "resolution": [1280, 720]}]})
        # Transkript gibt es schon (vor der Folien-Funktion entstanden) -> Folien werden nachgeholt
        w.db.save_transcript(oc, segments=[[0.0, 5.0, "Lyse"], [6.0, 11.0, "Thrombektomie"]], backend="x", model="y",
                             duration_s=12, wall_s=3, cost_usd=0, prompt="", hotwords="", meta={})
        got = []
        orig = vw.download

        def fake_download(url, dest, **kw):
            got.append(url)
            shutil.copy(video, dest)
            return dest.stat().st_size
        vw.download = fake_download
        try:
            w.run(once=True)
        finally:
            vw.download = orig
        assert got == ["https://v/gross.mp4"], got
        items = w.db.slide_items(oc)
        assert len(items) == 2 and "Thrombektomie" in items[1]["text"], items
        assert (tmp / "folien" / oc / items[0]["img"]).exists()
        hits = w_db.search("Thrombektomie", [vd.SCOPE])
        assert hits and any("Folie 2" in (w_db.get(h["url"])["text"]) for h in hits)
        svc = vd.VideoService(cfg.video_db_path, 0.4)
        lst, img = svc.slides_view(oc, cfg.video_slides_dir)
        assert img is None and lst["slides_total"] == 2 and lst["slides"][1]["folie"] == 2
        one, img = svc.slides_view(oc, cfg.video_slides_dir, at="0:08")
        assert one["folie"] == 2 and img[:2] == b"\xff\xd8" and "?t=" in one["link"], one
        assert not list((tmp / "work").glob("*.mp4"))
        assert vd.parse_ts("1:02:03") == 3723 and vd.parse_ts("12m30s") == 750 and vd.parse_ts("x") is None


def test_slides_crash_lock():
    with tempfile.TemporaryDirectory() as tmp:
        db = vd.VideoDB(str(Path(tmp) / "video.db"))
        with db._lock:
            db.db.execute("INSERT INTO slides (oc_id, status, attempts) VALUES ('a', 'running', 1), ('b', 'running', 2)")
        assert db.reset_slides() == 2
        assert db.slides("a")["status"] == "queued"
        b = db.slides("b")
        assert b["status"] == "failed" and b["error"].startswith("Abbruch")
        assert db.request_slides("b", priority=10) == "failed"   # Anfrage startet keinen neuen Absturz


def test_pick_slide_track():
    tr = [{"uri": "https://a/854.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4", "resolution": [854, 480]},
          {"uri": "https://a/1280.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4", "resolution": [1280, 720]},
          {"uri": "https://a/1920.mp4", "flavor": "presenter/delivery", "mimetype": "video/mp4", "resolution": [1920, 1080]},
          {"uri": "https://a/p1920.mp4", "flavor": "presentation/delivery", "mimetype": "video/mp4",
           "resolution": [1920, 1080]},
          {"uri": "https://a/x.m3u8", "flavor": "presentation/hls", "mimetype": "application/x-mpegURL"}]
    assert vd.pick_slide_track(tr) == "https://a/p1920.mp4"
    assert vd.pick_slide_track(tr[:3]) == "https://a/1280.mp4"
    assert vd.pick_slide_track([{"uri": "https://a/ton.m4a", "flavor": "x/y", "mimetype": "audio/mp4"}]) is None


def test_personal_data_scope():
    from lmu_mail_mcp import wissen as wis
    rows = "\n".join(f"{12345670 + i} Max Muster{i} 23,5 Punkte" for i in range(8))
    assert wis.personal_data("Ergebnisse Klausur\n" + rows)
    assert not wis.personal_data("Fusszeile 23528737 " * 30)          # wiederkehrende Kennung zaehlt einmal
    assert wis.moodle_doc_scope(5100, rows) == "moodle-privat:5100"
    assert wis.moodle_doc_scope(5100, "Folien Rechtsmedizin") == "moodle:5100"
    with tempfile.TemporaryDirectory() as tmp:
        db = WissenDB(str(Path(tmp) / "w.db"))
        db.upsert(url="u1", scope="moodle:1", source="moodle:1", title="Liste", text=rows, kind="moodle")
        db.upsert(url="u2", scope="moodle:1", source="moodle:1", title="Folien", text="Lyse", kind="moodle")
        db.upsert(url="u3", scope="moodle-privat:2", source="moodle:2", title="frei", text="nichts", kind="moodle")
        assert wis.reclassify_moodle_private(db) == 2
        assert db.get("u1")["scope"] == "moodle-privat:1" and db.get("u3")["scope"] == "moodle:2"
        assert sorted(db.moodle_scopes(max_age_s=0)) == ["moodle:1", "moodle:2"]


def test_medien_files():
    from PIL import Image, ImageDraw
    from lmu_mail_mcp import medien as md
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # PDF mit 3 Seiten: Seite 1 Abbildung mit Beschriftung, Logo auf allen Seiten
        pages = []
        logo = Image.new("RGB", (200, 200), (0, 120, 60))
        for i in range(3):
            pg = Image.new("RGB", (1240, 1754), "white")
            pg.paste(logo, (1000, 40))
            if i == 0:
                fig = Image.new("RGB", (700, 400), (230, 230, 250))
                ImageDraw.Draw(fig).text((40, 150), "Arteria cerebri media", fill="black", font_size=48)
                pg.paste(fig, (200, 500))
            pages.append(pg)
        src = tmp / "folien.pdf"
        pages[0].save(src, save_all=True, append_images=pages[1:], resolution=150)
        # Bilder einzeln einbetten geht mit PIL nicht (ganze Seite = ein Bild) -> Seite als Bild, Abdeckung ~100 %:
        imgs, n = md.extract_images(src, tmp / "img")
        assert n == 3
        jpg, w, h = md.render_page(src, 1, width=800)
        assert jpg[:2] == b"\xff\xd8" and w == 800
        db = md.MedienDB(str(tmp / "m.db"), str(tmp / "cache"), str(tmp / "bilder"))
        wdb = WissenDB(str(tmp / "w.db"))
        url = "https://www.med.moodle.elearning.lmu.de/webservice/pluginfile.php/1/mod_resource/content/1/folien.pdf"
        doc = "https://www.med.moodle.elearning.lmu.de/mod/resource/view.php?id=9"
        wdb.upsert(url=doc, scope="moodle:7", source="moodle:7", title="Kurs › Folien", text="Folien", kind="moodle")
        cp = tmp / "kopie.pdf"
        shutil.copy(src, cp)
        assert db.put(url + "?forcedownload=1", cp, doc_url=doc, scope="moodle:7", title="Kurs › Folien",
                      filename="folien.pdf", timemodified=5)
        assert not cp.exists() and db.is_cached(url, 5) and not db.is_cached(url, 6)
        assert [r["url"] for r in db.files_for(doc)] == [url] and db.has_media(url.replace("/webservice", ""))
        row = db.claim()
        res = md.process_file(db, wdb, row, tmp / "work")
        assert res["pages"] == 3 and db.file(url)["status"] == "done"
        # Absturz waehrend der Auswertung (z. B. Speichergrenze): einmal neu, beim zweiten Mal gesperrt
        url2 = url.replace("folien.pdf", "gross.pdf")
        cp2 = tmp / "kopie2.pdf"
        shutil.copy(src, cp2)
        assert db.put(url2, cp2, doc_url=doc, scope="moodle:7", title="Kurs › Gross", filename="gross.pdf",
                      timemodified=5)
        assert db.claim()["url"] == url2 and db.reset_running() == 1
        assert db.file(url2)["status"] == "queued" and db.file(url2)["attempts"] == 1
        assert db.claim()["url"] == url2 and db.reset_running() == 1
        f2 = db.file(url2)
        assert f2["status"] == "failed" and f2["error"].startswith("Abbruch") and db.claim() is None
        db.request(url2)                                   # Anfrage hebt die Sperre nach Absturz nicht auf
        assert db.file(url2)["status"] == "failed"
        db.remove(url2)
        # ohne eigene Texte/Bildtexte kein '#medien'-Eintrag noetig; Aufraeumen, wenn der Moodle-Eintrag weg ist
        with wdb._lock:
            wdb.db.execute("DELETE FROM docs WHERE url=?", (doc,))
        assert md.cleanup(db, wdb) == 1 and not db.files_for(doc) and not list((tmp / "cache").glob("*"))
        if shutil.which("soffice"):
            odp = tmp / "test.odt"
            import zipfile
            with zipfile.ZipFile(odp, "w") as z:
                z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
                z.writestr("META-INF/manifest.xml", '<?xml version="1.0"?><manifest:manifest xmlns:manifest='
                           '"urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry '
                           'manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                           '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                           '</manifest:manifest>')
                z.writestr("content.xml", '<?xml version="1.0"?><office:document-content xmlns:office="urn:oasis:'
                           'names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:'
                           'text:1.0"><office:body><office:text><text:p>Liquorpunktion Kontraindikationen</text:p>'
                           '</office:text></office:body></office:document-content>')
            pdf = md.to_pdf(odp, tmp / "work")
            assert pdf.exists() and "Liquorpunktion" in md.page_texts(pdf)[0]


def test_drive_oc_media():
    """Studi-Drive-Lauf mit nachgebildeter Google-API: PDF, Google-Folien und Bilddatei landen im Zwischenspeicher,
    unveraenderte Dateien werden nicht erneut geladen; Bilddatei bekommt Bildtext; Listen mit Matrikelnummern nicht."""
    import io
    import urllib.request
    from PIL import Image, ImageDraw
    from lmu_mail_mcp import medien as md
    from lmu_mail_mcp import wissen as wis
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pdf = io.BytesIO()
        Image.new("RGB", (600, 800), "white").save(pdf, "PDF")
        jpg = io.BytesIO()
        im = Image.new("RGB", (900, 400), "white")
        ImageDraw.Draw(im).text((40, 150), "Glomerulum Bowman-Kapsel", fill="black", font_size=56)
        im.save(jpg, "JPEG")
        listing = {"files": [
            {"id": "p1", "name": "Skript Niere.pdf", "mimeType": "application/pdf", "size": "2000",
             "modifiedTime": "2026-01-02T10:00:00.000Z", "webViewLink": "https://drive.google.com/file/d/p1/view?usp=drivesdk"},
            {"id": "s1", "name": "Folien Niere", "mimeType": "application/vnd.google-apps.presentation",
             "modifiedTime": "2026-01-03T10:00:00.000Z",
             "webViewLink": "https://docs.google.com/presentation/d/s1/edit?usp=drivesdk"},
            {"id": "j1", "name": "Histo Niere.jpg", "mimeType": "image/jpeg", "size": "5000",
             "modifiedTime": "2026-01-04T10:00:00.000Z", "webViewLink": "https://drive.google.com/file/d/j1/view?usp=drivesdk"},
        ]}
        calls = []

        def fake_urlopen(req, timeout=None):
            u = req.full_url if hasattr(req, "full_url") else req
            calls.append(u)
            if "?q=" in u:
                return io.BytesIO(json.dumps(listing).encode())
            if "/p1?alt=media" in u:
                return io.BytesIO(pdf.getvalue())
            if "/j1?alt=media" in u:
                return io.BytesIO(jpg.getvalue())
            if "/s1/export?mimeType=text" in u:
                return io.BytesIO("Folien Niere: Nephron, Glomerulum, Tubulus".encode())
            if "/s1/export?mimeType=application%2Fpdf" in u:
                return io.BytesIO(pdf.getvalue())
            raise AssertionError(u)
        saved = (urllib.request.urlopen, wis.google_key, wis.time.sleep, wis.MEDIA)
        urllib.request.urlopen, wis.google_key, wis.time.sleep = fake_urlopen, (lambda: "k"), (lambda s: None)
        wis.MEDIA = md.MedienDB(str(tmp / "m.db"), str(tmp / "cache"), str(tmp / "bilder"))
        try:
            wdb = WissenDB(str(tmp / "w.db"))
            src = {"id": "studi-drive", "folder_id": "root", "max_files": 50}
            wis.crawl_drive(wdb, src, log_fn=lambda m: None)
            got = sorted(r["filename"] for r in wis.MEDIA.q("SELECT filename FROM files"))
            assert got == ["Folien Niere.pdf", "Histo Niere.jpg", "Skript Niere.pdf"], got
            n = len(calls)
            wis.crawl_drive(wdb, src, log_fn=lambda m: None)          # unveraendert -> nur die Ordnerliste
            assert len(calls) == n + 1, calls[n:]
            # Bilddatei: Bild 1 = Seite 1, Bildtext im Index (scope public, Quelle medien:drive)
            url = "https://drive.google.com/file/d/j1/view?usp=drivesdk"
            row = wis.MEDIA.file(url)
            wis.MEDIA.request(url)
            row = wis.MEDIA.claim()
            while row["url"] != url:
                md.process_file(wis.MEDIA, wdb, row, tmp / "work")
                row = wis.MEDIA.claim()
            res = md.process_file(wis.MEDIA, wdb, row, tmp / "work")
            f = wis.MEDIA.file(url)
            imgs = json.loads(f["images"])
            assert res["pages"] == 1 and len(imgs) == 1 and "Glomerulum" in imgs[0].get("text", ""), imgs
            assert md.pdf_for(f) is not None and md.render_page(md.pdf_for(f), 1)[0][:2] == b"\xff\xd8"
            d = wdb.get(url + md.MEDIA_SUFFIX)
            assert d and d["scope"] == "public" and d["source"] == "medien:drive" and "Glomerulum" in d["text"]
            # OC (Bytes, Pruefsumme als Stand) und Datenschutz
            oc = "https://www.lmu-mecum.de/sites/default/files/info.pdf"
            assert wis.media_store_bytes(oc, pdf.getvalue(), scope="oc", filename="info.pdf", title="Info")
            assert wis.MEDIA.file(oc)["scope"] == "oc"
            liste = "\n".join(f"{12345670 + i} Name{i}" for i in range(8))
            assert not wis.media_store_bytes(oc + "x.pdf", pdf.getvalue(), scope="oc", filename="liste.pdf",
                                             title="Liste", text=liste)
            assert wis.MEDIA.file(oc + "x.pdf") is None
        finally:
            urllib.request.urlopen, wis.google_key, wis.time.sleep, wis.MEDIA = saved


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok ", name)
    print(f"{len(tests)} Tests bestanden")
