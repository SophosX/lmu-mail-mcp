"""Demo-/Testinstanz der Bruecke fuer UI-Tests der Web-Oberflaeche (ohne echte LMU-Zugriffe).

GreenMail wie in e2e_greenmail.py starten, dann:
  venv/bin/python tests/demo_web.py <arbeitsverzeichnis>
Port 18096; Wissensbasis = Kopie der Produktions-DB (Live-Pruefungen veraendern nur die Kopie).
Moodle/OC/Kalender/Telegram sind aus. Testkonto student1@campus.lmu.de / geheim123.
"""

from __future__ import annotations

import shutil
import smtplib
import ssl
import sqlite3
import sys
import time
from email.message import EmailMessage

import uvicorn

sys.path.insert(0, "/opt/lmu-mail-mcp")
from lmu_mail_mcp import config as C  # noqa: E402
from lmu_mail_mcp import mailbox as mb  # noqa: E402

work = sys.argv[1]
PORT = 18096
USER, PW = "student1@campus.lmu.de", "geheim123"
C.PROFILES["student"] = C.Profile(key="student", label="TEST", imap_host="127.0.0.1", imap_port=13993,
                                  smtp_host="127.0.0.1", smtp_port=13025,
                                  imap_user_candidates=("{email}",), smtp_user_candidates=("{email}",),
                                  requires_kennung=False)


def _insecure():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


mb._ssl_ctx = _insecure
src = sqlite3.connect("file:/var/lib/lmu-mail-mcp/wissen.db?mode=ro", uri=True)
dst = sqlite3.connect(f"{work}/wissen.db")
src.backup(dst)
dst.close()
src.close()

mails = [("Studierendensekretariat <studierende@lmu.de>", "Erinnerung: Rückmeldung zum Sommersemester 2027",
          "Liebe Studierende,\n\ndie Rückmeldefrist für das Sommersemester 2027 läuft vom 15.01. bis 15.02.2027. "
          "Bitte überweisen Sie den Semesterbeitrag rechtzeitig.\n\nIhr Studierendensekretariat"),
         ("Fachschaft Medizin <fs@example.org>", "Physikum-Infoabend am Donnerstag",
          "Hallo zusammen,\n\nam Donnerstag erklären wir alles zur Anmeldung zum Physikum. Kommt vorbei!"),
         ("Prof. Dr. Beispiel <beispiel@example.org>", "Skript Pharmakologie Woche 7", "Anbei das Skript.")]
with smtplib.SMTP("127.0.0.1", 13025) as s:
    for frm, subj, body in mails:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = frm, USER, subj
        m.set_content(body)
        s.send_message(m)

smtplib.SMTP.starttls = lambda self, *a, **k: (220, b"skip")   # GreenMail-Port 3025 ohne TLS


def _login(self, user, password, **kw):
    if (user, password) != (USER, PW):
        raise smtplib.SMTPAuthenticationError(535, b"bad")
    return (235, b"ok")


smtplib.SMTP.login = _login

cfg = C.Config(public_url=f"http://127.0.0.1:{PORT}", listen_port=PORT, db_path=f"{work}/state.db",
               wissen_db_path=f"{work}/wissen.db")
cfg.enable_moodle = cfg.enable_oc = cfg.enable_calendar = cfg.enable_telegram = False
from lmu_mail_mcp.server import App  # noqa: E402

app = App(cfg)
app.store.set_flag(USER, "oc_checked")
time.sleep(0.5)
uvicorn.run(app.http_app(), host="127.0.0.1", port=PORT, log_level="warning")
