"""H5P-Lektionen: Text, Antworten, Bilder und Videos aus der Moodle-Seite (offline, Attrappe statt Moodle)."""

import io
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lmu_mail_mcp import h5p, mwn, wissen as wis  # noqa: E402

B = "https://moodle.example"
PARAMS = {
    "presentation": {"slides": [
        {"elements": [{"x": 1, "action": {"library": "H5P.AdvancedText 1.1", "subContentId": "abc",
                                          "params": {"text": "<h2>Betalaktame</h2><p>Hemmen die <b>Transpeptidase</b>"
                                                             "&nbsp;(PBP)</p><ul><li>Penicilline</li><li>Cephalosporine"
                                                             "</li></ul>"}, "metadata": {"title": "Unbenannt"}}},
                      {"action": {"library": "H5P.Image 1.1", "params": {
                          "contentName": "Image", "alt": "Zellwand", "file": {
                              "path": "images/a.png", "mime": "image/png", "width": 5, "copyright": {"title": "XX"}}}}}]},
        {"elements": [{"action": {"library": "H5P.MultiChoice 1.16", "params": {
            "question": "<p>Was hemmt Vancomycin?</p>", "answers": [
                {"correct": True, "text": "<div>Zellwandsynthese</div>", "tipsAndFeedback": {"chosenFeedback": "Genau"}},
                {"correct": False, "text": "<div>Gyrase</div>"}],
            "UI": {"checkAnswerButton": "Überprüfen"}, "behaviour": {"enableRetry": True},
            "confirmCheck": {"header": "Beenden?"}}}}]}]},
    "interactiveVideo": {"video": {"files": [{"path": "https://opencast.lmu.de/x.mp4", "mime": "video/mp4"}],
                                   "startScreenOptions": {"title": "Antibiotika"}},
                         "assets": {"interactions": [{"duration": {"from": 75.2, "to": 80}, "action": {
                             "library": "H5P.TrueFalse 1.8", "params": {"question": "Penicillin ist bakterizid",
                                                                        "correct": "true", "l10n": {"trueText": "Wahr"}}}}]},
                         "summary": {"task": {"params": {"intro": "Fasse zusammen", "summaries": [
                             {"summary": ["Richtige Aussage", "Falsche Aussage"]}]}}}},
    "checkAnswer": "Knopf"}


def page() -> str:
    data = {"baseUrl": B, "contents": {"cid-7": {"library": "H5P.CoursePresentation 1.25", "title": "Antibiotika Teil 1",
            "jsonContent": json.dumps(PARAMS), "contentUrl": f"{B}/pluginfile.php/9/mod_hvp/content/7"}}}
    return "<script>var H5PIntegration = " + json.dumps(data).replace("/", "\\/") + ";\nvar x = {};</script>"


def png() -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (2400, 600), (200, 0, 0, 128)).save(b, "PNG")
    return b.getvalue()


def test_extract():
    p = h5p.parse_page(page())
    r = h5p.extract(p["params"], p["content_url"])
    t = r["text"]
    for s in ("## Folie 1", "Betalaktame", "Hemmen die Transpeptidase (PBP)", "- Penicilline", "Zellwand", "[Bild 1]",
              "Was hemmt Vancomycin?", "- [richtig] Zellwandsynthese", "(Genau)", "- [falsch] Gyrase",
              "## Im Video bei 01:15", "Penicillin ist bakterizid", "Richtige Antwort: wahr",
              "- [richtig] Richtige Aussage", "- [falsch] Falsche Aussage"):
        assert s in t, (s, t)
    for s in ("Überprüfen", "Knopf", "Unbenannt", "Beenden", "XX", "Wahr\n"):
        assert s not in t, (s, t)
    assert r["images"] == [f"{B}/pluginfile.php/9/mod_hvp/content/7/images/a.png"]
    assert r["videos"] == ["https://opencast.lmu.de/x.mp4"]
    for bad in ("<html>nichts</html>", "H5PIntegration = {kaputt", 'H5PIntegration = {"contents": {}};'):
        try:
            h5p.parse_page(bad)
            raise AssertionError(bad)
        except h5p.H5PError:
            pass


def test_images_pdf():
    from lmu_mail_mcp import medien as md
    with tempfile.TemporaryDirectory() as tmp:
        f = str(Path(tmp) / "b.pdf")
        assert h5p.images_pdf([png(), b"kein bild", png()], f) == 2
        assert md.pdf_pages(Path(f)) == 3
        jpg, w, h = md.render_page(Path(f), 1)
        assert jpg[:2] == b"\xff\xd8" and w > h


class FakeWeb(h5p.MoodleWeb):
    logins = 0
    logout = False

    def _login(self, ctx):
        FakeWeb.logins += 1
        web = self

        class H:
            def get(self, url):
                if web.logout:
                    FakeWeb.logout = False
                    return mwn.Resp(200, B + "/login/index.php", "")
                return mwn.Resp(200, url, page())

            def download(self, url, limit):
                return 200, url, "image/png", "a.png", png()
        return H()


def test_index_entry():
    ctx = SimpleNamespace(email="a@example.org", login="a", password="x")
    url = f"{B}/mod/hvp/view.php?id=1"
    stored = []
    with tempfile.TemporaryDirectory() as tmp:
        db = wis.WissenDB(str(Path(tmp) / "w.db"))
        moodle = SimpleNamespace(web=FakeWeb(B))
        alt = wis.MEDIA, wis.media_store
        wis.MEDIA = SimpleNamespace(cache_dir=Path(tmp) / "c")
        wis.media_store = lambda u, t, **kw: stored.append((u, kw["filename"], Path(t).stat().st_size)) or True
        try:
            args = (db, moodle, ctx, 5057, "moodle:5057", url, "Pharma › 21.2 Antibiotika Teil 1", ["Typ: hvp"])
            assert wis._h5p_doc(*args, force=False) and FakeWeb.logins == 0, "Hintergrund-Index laedt keine Lektion"
            assert "lmu_wissen_seite" in db.get(url)["text"]
            FakeWeb.logout = True
            assert wis._h5p_doc(*args, force=True) and FakeWeb.logins == 2
            d = db.get(url)
            assert "Transpeptidase" in d["text"] and d["scope"] == "moodle:5057" and d["lastmod"].startswith("h5p:")
            assert stored and stored[0][:2] == (url, "21.2 Antibiotika Teil 1 (Bilder).pdf") and stored[0][2] > 500
            assert not wis._h5p_doc(*args, force=False) and not wis._h5p_doc(*args, force=True)
            assert "Transpeptidase" in db.get(url)["text"] and len(stored) == 1, "Inhalt bleibt beim normalen Index"
        finally:
            wis.MEDIA, wis.media_store = alt


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
