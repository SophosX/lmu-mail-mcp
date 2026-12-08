"""Werkzeuge der KI-Antwort (nur lesend) - dieselben Funktionen, die Bots ueber die Bruecke nutzen.

Jedes Werkzeug laeuft im Namen der angemeldeten Person (GrantCtx) und sieht nur deren Daten. Nichts sendet, bucht
oder loescht. Ergebnisse werden gekuerzt, damit der Kontext klein bleibt. Eingaben werden selbst geprueft
(gestreamte Werkzeug-Eingaben koennen unvollstaendig sein).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any

import anyio

from . import kalender as kal
from . import mailbox as mb
from . import ranking

log = logging.getLogger("lmu_mail_mcp.ki_tools")
MAX_RESULT = 9000


def _tool(name: str, desc: str, props: dict, required: list[str] | None = None) -> dict:
    return {"name": name, "description": desc, "eager_input_streaming": True,
            "input_schema": {"type": "object", "properties": props, "required": required or [],
                             "additionalProperties": False}}


S = {"type": "string"}
I = {"type": "integer"}
DATE = {"type": "string", "description": "YYYY-MM-DD"}

TOOLS = [
    _tool("noten_oc", "Eigene veröffentlichte Prüfungsergebnisse aus dem OC (Punkte, Note) - nur die Zeile der "
          "Person. Braucht einmal die Matrikelnummer (wird gespeichert).",
          {"fach": {**S, "description": "z. B. 'Pharmakologie', leer = alle"}, "matrikelnummer": S}),
    _tool("noten_moodle", "Eigene Bewertungen in Med.Moodle (Notenspiegel). Ohne kurs_id: Übersicht aller Kurse.",
          {"kurs_id": I}),
    _tool("noten_lsf", "OFFIZIELLER Notenspiegel aus dem LSF (Prüfungsamt/Dekanat): Leistungen je Studiengang mit "
          "Prozent, Note, bestanden/nicht bestanden - erste Wahl für Noten. bericht: 'Leistungsübersicht' (Standard), "
          "'Modul 23', 'Bescheinigung'; studiengang: 'Medizin' (Standard) oder z. B. 'Philosophie'.",
          {"studiengang": S, "bericht": S}),
    _tool("lsf_seite", "Liest eine LSF-Seite (nur lesen; Pfade aus vorherigen Ergebnissen), z. B. Stundenplan oder "
          "'Info über angemeldete Prüfungen'.", {"pfad": S}, ["pfad"]),
    _tool("stundenplan", "Eigener OC-Stundenplan (Vorlesungen, Seminare, Prüfungen) im Zeitraum; optional mit "
          "Suchwörtern. Standard: heute bis +14 Tage, max. 120 Tage.",
          {"von": DATE, "bis": DATE, "suche": S}),
    _tool("oc_kurse", "Eigene gebuchte OC-Kurse (optional nach Name/Semester filtern).",
          {"suche": S, "semester": S}),
    _tool("moodle_kurse", "Eigene Med.Moodle-Kurse mit kurs_id.", {"suche": S}),
    _tool("moodle_termine", "Anstehende Moodle-Termine/Abgaben der Person.", {"tage": I}),
    _tool("mail_suche", "Durchsucht das eigene LMU-Postfach (alle Ordner) nach Stichwörtern und/oder Absender; "
          "neueste zuerst. Liefert Kopfdaten mit ordner+uid zum Lesen.",
          {"suchbegriffe": S, "absender": S, "max": I}),
    _tool("mail_lesen", "Liest eine eigene Mail (Text, Anhänge-Namen).", {"ordner": S, "uid": I}, ["ordner", "uid"]),
    _tool("telegram_suche", "Durchsucht die vom Nutzer freigegebenen eigenen Telegram-Gruppen.",
          {"suchbegriffe": S}, ["suchbegriffe"]),
    _tool("wissen_suche", "Weitere Suche in der Wissensbasis (LMU-/Fakultäts-/Fachschaftsseiten, OC-Infos, "
          "Moodle-Kursinhalte). Treffer mit url; belegen als [Q:url].", {"frage": S}, ["frage"]),
    _tool("dokument_lesen", "Liest ein Dokument der Wissensbasis live (url aus Quellen oder wissen_suche); "
          "optional nur Zeilen mit Suchwörtern.", {"url": S, "suche": S}, ["url"]),
    _tool("altfragen", "Alte Klausurfragen (Altfragen) zum Thema, falls für die Person freigeschaltet.",
          {"thema": S, "fach": S}, ["thema"]),
    _tool("oc_seite", "Liest eine beliebige OC-Seite (nur lesen) mit Links zum Weiterklicken. Startpunkte: "
          "/de/oc_event/course_list (Meine Kurse), /de/user_activity_tree/all (Meine Akte), /de/node/183669 "
          "(Informationen), /de/node/396765 (Prüfungsankündigungen).", {"pfad": S}, ["pfad"]),
    _tool("oc_kurs", "Details eines OC-Kurses inkl. Ressourcen (Dateien, z. B. Aushänge/Ergebnisse) mit "
          "resource_id.", {"kurs_id": I}, ["kurs_id"]),
    _tool("oc_ressource", "Liest eine OC-Datei (resource_id aus oc_kurs). Ergebnislisten werden auf die Zeile der "
          "Person gefiltert (Matrikelnummer).", {"resource_id": I, "suche": S}, ["resource_id"]),
    _tool("moodle_kursinhalt", "Inhalt eines eigenen Moodle-Kurses (Abschnitte, Dateien, Links; kurs_id aus "
          "moodle_kurse).", {"kurs_id": I, "abschnitt": S}, ["kurs_id"]),
]


def _clip(obj: Any) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= MAX_RESULT else s[:MAX_RESULT] + ' …"(gekürzt)"'


def _str(v, n=200) -> str | None:
    return str(v).strip()[:n] if isinstance(v, (str, int)) and str(v).strip() else None


def _int(v, lo, hi, default=None):
    try:
        x = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _date(v, default: dt.date) -> dt.date:
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return default


LABELS = {"noten_oc": "liest deine OC-Ergebnisse", "noten_moodle": "liest deine Moodle-Noten",
          "noten_lsf": "liest deinen offiziellen Notenspiegel (LSF)", "lsf_seite": "schaut im LSF nach",
          "stundenplan": "schaut in deinen Stundenplan", "oc_kurse": "liest deine OC-Kurse",
          "moodle_kurse": "liest deine Moodle-Kurse", "moodle_termine": "prüft deine Moodle-Termine",
          "mail_suche": "durchsucht dein Postfach", "mail_lesen": "liest eine Mail",
          "telegram_suche": "durchsucht deine Telegram-Gruppen", "wissen_suche": "sucht weiter",
          "dokument_lesen": "liest ein Dokument", "altfragen": "sucht Altfragen",
          "oc_seite": "schaut im OC nach", "oc_kurs": "öffnet einen OC-Kurs", "oc_ressource": "liest eine OC-Datei",
          "moodle_kursinhalt": "öffnet einen Moodle-Kurs"}


def _summary(name: str, res: Any) -> str:
    """Kurze Zusammenfassung eines Werkzeug-Ergebnisses fuer die Schrittanzeige."""
    if not isinstance(res, dict):
        return "erledigt"
    if res.get("fehler"):
        return "nicht möglich"
    for key, word in (("mails", "Mails"), ("termine", "Termine"), ("nachrichten", "Nachrichten"),
                      ("treffer", "Treffer"), ("fragen", "Altfragen"), ("courses", "Kurse"), ("results", "Ergebnisse"),
                      ("grades", "Bewertungen"), ("events", "Termine")):
        v = res.get(key)
        if isinstance(v, list):
            return f"{len(v)} {word}" if v else "nichts gefunden"
    if name == "dokument_lesen":
        return "gelesen"
    return "erledigt"


class ToolRunner:
    """Fuehrt Werkzeuge fuer eine Person aus; merkt sich gelesene Dokumente (fuer Belege [Q:url])."""

    def __init__(self, app, g, ctx):
        self.app, self.g, self.ctx = app, g, ctx
        self.docs: dict[str, str] = {}      # url -> Titel
        self.lsf_report: str | None = None  # zuletzt gelesener LSF-Bericht (-> Knopf "PDF herunterladen")
        self.used: list[str] = []
        self.personal = False               # private Daten im Kontext -> keine Web-Suche mehr
        self.last_summary = ""

    async def run(self, name: str, inp: dict) -> str:
        if not isinstance(inp, dict):
            return _clip({"fehler": "Ungültige Eingabe."})
        self.used.append(name)
        try:
            res = await getattr(self, "t_" + name)(inp)
        except AttributeError:
            res = {"fehler": f"Unbekanntes Werkzeug {name}."}
        except Exception as ex:  # noqa: BLE001
            log.warning("KI-Werkzeug %s: %s", name, type(ex).__name__)
            res = {"fehler": str(ex)[:300] or type(ex).__name__}
        self.app.store.audit(email=self.g.email, grant_id=self.g.id, client="Web (studi) KI", action=f"ki_{name}")
        self.last_summary = _summary(name, res)
        return _clip(res)

    async def _thread(self, fn):
        return await anyio.to_thread.run_sync(fn)

    # ---- Noten
    async def t_noten_oc(self, inp):
        self.personal = True
        if not self.app.cfg.enable_oc:
            return {"fehler": "OC ist deaktiviert."}
        sid = _str(inp.get("matrikelnummer"), 12)
        if sid and re.fullmatch(r"\d{7,10}", sid):
            self.app.store.set_student_id(self.g.email, sid)
        sid = self.app.store.get_student_id(self.g.email)
        if not sid:
            return {"fehler": "Matrikelnummer unbekannt - bitte die Person einmal danach fragen (wird gespeichert)."}
        return await self._thread(lambda: self.app.oc.exam_results(self.ctx, sid, _str(inp.get("fach"), 80)))

    async def t_noten_moodle(self, inp):
        self.personal = True
        return await self._thread(lambda: self.app.moodle.grades(self.ctx, _int(inp.get("kurs_id"), 1, 10**7)))

    # ---- Stundenplan / Kurse / Termine
    async def t_stundenplan(self, inp):
        self.personal = True
        today = dt.datetime.now(kal.TZ).date()
        a = _date(inp.get("von"), today)
        b = _date(inp.get("bis"), a + dt.timedelta(days=14))
        if b < a:
            a, b = b, a
        b = min(b, a + dt.timedelta(days=120))
        events, _ts = await self._thread(lambda: self.app.calendar.events(self.ctx))
        sel = kal.select(events, a, b, _str(inp.get("suche"), 100))
        return {"von": a.isoformat(), "bis": b.isoformat(), "anzahl": len(sel),
                "termine": [e.to_dict(False) for e in sel[:120]]}

    async def t_oc_kurse(self, inp):
        self.personal = True
        return await self._thread(lambda: self.app.oc.my_courses(self.ctx, _str(inp.get("suche"), 80),
                                                                 _str(inp.get("semester"), 20)))

    async def t_moodle_kurse(self, inp):
        self.personal = True
        return await self._thread(lambda: self.app.moodle.courses(self.ctx, _str(inp.get("suche"), 80)))

    async def t_moodle_termine(self, inp):
        self.personal = True
        return await self._thread(lambda: self.app.moodle.upcoming(self.ctx, _int(inp.get("tage"), 1, 180, 21)))

    # ---- Mail / Telegram
    async def t_mail_suche(self, inp):
        self.personal = True
        words, frm = _str(inp.get("suchbegriffe"), 200), _str(inp.get("absender"), 100)
        groups = ranking.mail_groups(words) if words else None
        n = _int(inp.get("max"), 1, 15, 8)
        acct = self.app._acct_for(self.g, self.ctx)
        res = await self._thread(lambda: self.app._imap(acct, lambda c: mb.search_messages(
            c, folder="INBOX", all_folders=True, text=None, from_addr=frm, to_addr=None, subject=None, body=None,
            since=None, before=None, unread=None, flagged=None, limit=n, text_groups=groups or None)))
        return {"treffer": res.get("total_matches"), "mails": [
            {k: m.get(k) for k in ("folder", "uid", "date", "from", "subject", "unread", "probably_has_attachments")}
            for m in res.get("messages", [])]}

    async def t_mail_lesen(self, inp):
        self.personal = True
        folder, uid = _str(inp.get("ordner"), 200), _int(inp.get("uid"), 1, 10**9)
        if not folder or not uid:
            return {"fehler": "ordner und uid nötig (aus mail_suche)."}
        acct = self.app._acct_for(self.g, self.ctx)
        m = await self._thread(lambda: self.app._imap(acct, lambda c: mb.read_message(c, folder, uid, False, 6000,
                                                                                      False)))
        return {k: m.get(k) for k in ("from", "to", "date", "subject", "body", "attachments")}

    async def t_telegram_suche(self, inp):
        self.personal = True
        app = self.app
        if not (app.cfg.enable_telegram and app.tg.available()):
            return {"fehler": "Telegram ist nicht eingerichtet."}
        key = await self._thread(lambda: app.tg.key_for(self.ctx.email, self.ctx.password, False))
        if not key or not app.tg.account(self.ctx.email, key):
            return {"fehler": "Telegram ist nicht verbunden (Seite Quellen)."}
        res = await app.tg.search(self.ctx.email, key, _str(inp.get("suchbegriffe"), 100) or "", None, 12)
        return {"nachrichten": [{"chat": m["chat"], "datum": m["date"], "von": m.get("from"),
                                 "text": (m.get("text") or "")[:500]} for m in res.get("messages", [])]}

    # ---- Wissen / Dokumente / Altfragen
    async def t_wissen_suche(self, inp):
        q = _str(inp.get("frage"), 200)
        if not q:
            return {"fehler": "frage fehlt"}
        app = self.app
        scopes = [x for x in await self._thread(lambda: app._wissen_scopes(self.ctx, [], kick=False))
                  if not x.startswith("altfragen:")]
        res = await self._thread(lambda: ranking.rank(app.wissen, q, scopes, limit=6))
        out = []
        for r in res["rows"]:
            t = ranking.nice_title(r["title"], r["kind"])
            self.docs[r["url"]] = t
            out.append({"url": r["url"], "titel": t, "ausschnitt": (r.get("snip") or "")[:400],
                        "veraltet": r["_akt"]["note"]})
        return {"treffer": out, "kommende_termine": [
            {"datum": it["date"].isoformat(), "text": it["text"], "url": it["url"]} for it in res["timeline"]]}

    async def t_dokument_lesen(self, inp):
        url = _str(inp.get("url"), 600)
        if not url:
            return {"fehler": "url fehlt"}
        if url.startswith("mail:"):
            return {"fehler": "Mails mit mail_lesen öffnen."}
        doc = await self._thread(lambda: self.app.doc_live(self.ctx, url, _str(inp.get("suche"), 100), 8000))
        self.docs[url] = ranking.nice_title(doc["title"], doc.get("type", ""))
        if doc.get("scope") != "public":
            self.personal = self.personal or doc.get("scope") == "oc"
        return {k: doc.get(k) for k in ("title", "document_date", "live_check", "text", "matching_lines")}

    async def t_altfragen(self, inp):
        app = self.app
        scopes = [x for x in await self._thread(lambda: app._wissen_scopes(self.ctx, [], kick=False))
                  if x.startswith("altfragen:")]
        if not scopes:
            return {"fehler": "Keine Altfragen freigeschaltet."}
        hits = await self._thread(lambda: app._altfragen_hybrid(_str(inp.get("thema"), 200) or "", scopes,
                                                                _str(inp.get("fach"), 60), 8))
        return {"fragen": [app._altfrage(h, short=True) for h in hits]}


    # ---- Erkunden (wie der Bot ueber die Bruecke)
    async def t_oc_seite(self, inp):
        self.personal = True
        path = _str(inp.get("pfad"), 300) or "/de/oc_event/course_list"
        return await self._thread(lambda: self.app.oc.page(self.ctx, path, 12000))

    async def t_oc_kurs(self, inp):
        self.personal = True
        cid = _int(inp.get("kurs_id"), 1, 10**8)
        if not cid:
            return {"fehler": "kurs_id fehlt"}
        info = await self._thread(lambda: self.app.oc.course(self.ctx, cid))
        info["text"] = (info.get("text") or "")[:3000]
        return info

    async def t_oc_ressource(self, inp):
        self.personal = True
        rid = _int(inp.get("resource_id"), 1, 10**9)
        if not rid:
            return {"fehler": "resource_id fehlt"}
        sid = self.app.store.get_student_id(self.g.email)
        return await self._thread(lambda: self.app.oc.resource(self.ctx, rid, sid, _str(inp.get("suche"), 80), 8000))

    async def t_moodle_kursinhalt(self, inp):
        self.personal = True
        cid = _int(inp.get("kurs_id"), 1, 10**7)
        if not cid:
            return {"fehler": "kurs_id fehlt"}
        return await self._thread(lambda: self.app.moodle.contents(self.ctx, cid, _str(inp.get("abschnitt"), 80),
                                                                   False))


    # ---- LSF (offizieller Notenspiegel)
    async def t_noten_lsf(self, inp):
        self.personal = True
        rep = _str(inp.get("bericht"), 40)
        if rep:
            rep = rep.lower().replace("ü", "ue").replace("leistungsuebersicht", "leistungs")
        res = await self._thread(lambda: self.app.lsf.grades(self.ctx, _str(inp.get("studiengang"), 60), rep, 20000))
        if isinstance(res, dict) and res.get("report"):
            self.lsf_report = res["report"]
            res["download"] = ("Die Person kann jeden dieser Berichte auf der Plattform als PDF herunterladen: "
                               "Aktion typ 'lsf_bericht' mit 'bericht' = Titel aus reports.")
        return res

    async def t_lsf_seite(self, inp):
        self.personal = True
        return await self._thread(lambda: self.app.lsf.page(self.ctx, _str(inp.get("pfad"), 400) or
                                                            "/qisserver/rds?state=user&type=0", 12000))
