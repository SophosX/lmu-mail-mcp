"""Offline-Tests: gleichzeitige PDF-Zugriffe, Text alter PowerPoint-/Word-Dateien, IPv4 zuerst (kein Netz noetig).

Ausfuehren:  /opt/lmu-mail-mcp/venv/bin/python /opt/lmu-mail-mcp/tests/test_pdfdatei.py
"""

from __future__ import annotations

import collections
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lmu_mail_mcp import medien as md  # noqa: E402
from lmu_mail_mcp import oc as ocm  # noqa: E402
from lmu_mail_mcp import wissen as wis  # noqa: E402

B = "https://www.med.moodle.elearning.lmu.de"
DOC = f"{B}/mod/resource/view.php?id=1"
DATEI = f"{B}/webservice/pluginfile.php/9/mod_resource/content/1/Seminar.pps"


def text_pdf(path: Path, seiten: list[str], flaechen: int = 0) -> Path:
    """Kleine PDF mit echter Textebene (ohne Zusatzbibliothek)."""
    n = len(seiten)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Count {n} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(n))}] >>".encode(),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, t in enumerate(seiten):
        zeilen = "".join(f"({z}) Tj 0 -14 Td " for z in t.split("\n"))
        # viele kleine Flaechen: Laden und Zeichnen dauern lange genug, dass sich Zugriffe wirklich ueberschneiden
        grafik = " ".join(f"{(j * 7) % 500} {(j * 13) % 800} {5 + j % 60} {5 + j % 40} re f" for j in range(flaechen))
        strom = f"0.9 g {grafik} 0 g BT /F1 12 Tf 40 780 Td {zeilen} ET".encode()
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {5 + 2 * i} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(strom), strom))
    out, pos = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        pos.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % p for p in pos)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(out)
    return path


def test_gleichzeitige_zugriffe():
    """Ohne Sperre: "Data format error" fuer alle weiteren Dateien oder Absturz des Prozesses."""
    with tempfile.TemporaryDirectory() as tmp:
        pdfs = [text_pdf(Path(tmp) / f"{k}.pdf", [f"Datei {k} Seite {i}\n" + "\n".join(f"Zeile {z}" for z in range(40))
                                                  for i in range(1, 31)], flaechen=1500) for k in range(3)]
        ergebnis: collections.Counter = collections.Counter()

        def arbeit(k: int):
            for i in range(24):
                j = (k + i) % 3
                p = pdfs[j]
                try:
                    if i % 4 == 0:
                        ok = md.render_page(p, 1 + i, width=500)[0][:2] == b"\xff\xd8"
                    elif i % 4 == 1:
                        ok = md.page_texts(p)[4].startswith(f"Datei {j} Seite 5")
                    elif i % 4 == 2:
                        ok = ocm._pdf_text_layer(str(p))[1] == 30
                    else:
                        ok = f"Datei {j} Seite 30" in wis.extract_pdf(p.read_bytes())[1]
                    ergebnis["ok" if ok else "falsch"] += 1
                except Exception as ex:  # noqa: BLE001
                    ergebnis[f"{type(ex).__name__}: {ex}"] += 1
        ts = [threading.Thread(target=arbeit, args=(k,)) for k in range(6)]          # wie parallele Werkzeugaufrufe
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert dict(ergebnis) == {"ok": 6 * 24}, dict(ergebnis)
        assert len(md.page_texts(pdfs[0])) == 30          # danach weiter benutzbar


def test_fehler_gibt_sperre_frei():
    with tempfile.TemporaryDirectory() as tmp:
        kaputt = Path(tmp) / "kaputt.pdf"
        kaputt.write_bytes(b"kein PDF")
        gut = text_pdf(Path(tmp) / "gut.pdf", ["Text"])
        for f in (lambda: md.page_texts(kaputt), lambda: md.render_page(gut, 7)):
            try:
                f()
            except Exception:  # noqa: BLE001 - erwartet
                pass
            else:
                raise AssertionError("Fehler erwartet")
        got = []
        t = threading.Thread(target=lambda: got.append(md.page_texts(gut)), daemon=True)
        t.start()
        t.join(10)
        assert got == [["Text"]]


def _app(tmp: Path, scopes=("public", "moodle:5")):
    from lmu_mail_mcp.server import App
    app = App.__new__(App)
    app.wissen = wis.WissenDB(str(tmp / "w.db"))
    app.medien = md.MedienDB(str(tmp / "m.db"), str(tmp / "cache"), str(tmp / "bilder"))
    app._wissen_scopes = lambda ctx, notes, kick=True: list(scopes)
    app._live_doc = lambda ctx, row: (row, "index")
    app.wissen.upsert(url=DOC, scope="moodle:5", source="moodle:5", title="Seminar Neuroradiologie", kind="pdf",
                      text="Seminar Neuroradiologie")
    src = tmp / "quelle.pps"
    src.write_bytes(b"\xd0\xcf\x11\xe0alt")
    app.medien.put(DATEI, src, doc_url=DOC, scope="moodle:5", title="Seminar", filename="Seminar.pps", timemodified=1)
    return app


def test_alte_powerpoint_hat_text():
    ctx = SimpleNamespace(email="test@example.org")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        app = _app(tmp)
        # noch nicht umgewandelt: Hinweis statt nur der Ueberschrift, Datei rueckt nach vorn
        r = app.doc_live(ctx, DOC, None, 5000)
        assert "aufbereitet" in r["pages_and_images"]["note"]
        assert app.medien.file(DATEI)["priority"] == 10
        fehler = {"filename": "Seminar.pps", "extract_error": "Dateityp wird nicht als Text unterstuetzt."}
        assert "note" in app._moodle_datei_text(dict(fehler), DATEI + "?forcedownload=1", None, None, 5000)
        # umgewandelt
        pdf = text_pdf(tmp / "um.pdf", ["Schlaganfall", "MRT Diffusion\nMediainfarkt links"])
        app.medien.done(DATEI, pdf_path=str(pdf), pages=2, images=[{"n": 1, "pages": [2], "w": 9, "h": 9, "path": "x"}])
        app.wissen.upsert(url=DATEI + md.MEDIA_SUFFIX, scope="moodle:5", source="medien:5", title="Seminar.pps",
                          kind="dateiinhalt", text="[Seite 2] MRT Diffusion Mediainfarkt links")
        r = app.doc_live(ctx, DOC, None, 5000)
        assert r["text"].startswith("Seminar Neuroradiologie") and "Mediainfarkt links" in r["text"]
        assert r["pages_and_images"]["pages"] == 2 and r["pages_and_images"]["images"] == 1
        assert app.doc_live(ctx, DOC, "mediainfarkt", 5000)["matching_lines"]
        # der #medien-Eintrag selbst: Text nicht doppelt, Bildhinweis ja
        r = app.doc_live(ctx, DATEI + md.MEDIA_SUFFIX, None, 5000)
        assert r["text"].count("Mediainfarkt") == 1 and r["pages_and_images"]["images"] == 1
        # moodle_read_file
        r = app._moodle_datei_text(dict(fehler), DATEI + "?forcedownload=1", None, None, 5000)
        assert "extract_error" not in r and r["pages"] == 2 and "[Seite 2]\nMRT Diffusion" in r["text"]
        assert app._moodle_datei_text(dict(fehler), DATEI, None, "mediainfarkt", 5000)["matching_lines"]
        # lesbare und unbekannte Dateien bleiben unveraendert
        assert app._moodle_datei_text({"text": "x"}, DATEI, None, None, 5000) == {"text": "x"}
        assert app._moodle_datei_text(dict(fehler), DATEI + "x", None, None, 5000) == fehler


def test_privater_dateitext_bleibt_privat():
    """Ist der Dateiinhalt als privat eingestuft (Daten anderer Studierender), erscheint er nicht beim Dokument."""
    ctx = SimpleNamespace(email="test@example.org")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        app = _app(tmp)
        app.medien.done(DATEI, pdf_path=str(text_pdf(tmp / "um.pdf", ["geheim"])), pages=1, images=[])
        app.wissen.upsert(url=DATEI + md.MEDIA_SUFFIX, scope=f"{wis.PRIVATE_PREFIX}5", source="medien:5", title="x",
                          kind="dateiinhalt", text="geheime Liste")
        r = app.doc_live(ctx, DOC, None, 5000)
        assert "geheim" not in str(r)


def test_ipv4_zuerst():
    """Antwortet ein Server ueber IPv6 nicht, darf nicht jeder Aufruf erst dessen Zeitlimit abwarten."""
    import socket
    v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0))
    v4 = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443))
    alt = wis._orig_getaddrinfo
    try:
        wis._orig_getaddrinfo = lambda host, *a, **kw: [v6, v4]
        assert socket.getaddrinfo("www.med.moodle.elearning.lmu.de", 443) == [v4, v6]
        assert socket.getaddrinfo("www.googleapis.com", 443) == [v4]
        wis._orig_getaddrinfo = lambda host, *a, **kw: [v6]
        assert socket.getaddrinfo("nur-v6.example.org", 443) == [v6]
    finally:
        wis._orig_getaddrinfo = alt


if __name__ == "__main__":
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        fn()
        print("ok ", name, flush=True)
    print(f"{len(tests)} Tests bestanden")
