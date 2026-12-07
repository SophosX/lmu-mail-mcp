"""Webseiten zum Verbinden von Telegram und zur Auswahl der freigegebenen Gruppen (/tg/<token>).

Ohne JavaScript (CSP des Portals): Waehrend auf den QR-Scan gewartet wird, laedt sich die Seite alle 4 s neu.
"""

from __future__ import annotations

import asyncio
import html

import segno
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .telegram import TelegramService, TgError
from .web import page


def e(s) -> str:
    return html.escape(str(s or ""), quote=True)


class TgWeb:
    def __init__(self, cfg, store, tg: TelegramService, web):
        self.cfg = cfg
        self.store = store
        self.tg = tg
        self.web = web

    def _expired(self) -> Response:
        return page(self.cfg, "Link abgelaufen", """<h1>Link abgelaufen</h1><div class="card"><p>Dieser Link ist
nicht mehr gueltig (30 Minuten). Bitte deinen Assistenten erneut nach dem Telegram-Link fragen
(<code>telegram_manage</code>) oder unter <a href="/konto">Mein Konto</a> einen neuen erzeugen.</p></div>""", 404)

    async def _form(self, request: Request, token: str):
        lc = self.tg.get_link(token)
        if not lc:
            return None, None
        form = await request.form()
        if str(form.get("csrf", "")) != lc.csrf:
            return None, None
        return lc, form

    async def show(self, request: Request) -> Response:
        token = request.path_params["token"]
        lc = self.tg.get_link(token)
        if not lc:
            return self._expired()
        if not self.tg.available():
            return page(self.cfg, "Telegram", '<h1>Telegram verbinden</h1><div class="box err">Telegram ist auf '
                                              'diesem Server noch nicht eingerichtet.</div>')
        acc = self.tg.account(lc.email, lc.key)
        if acc and lc.status != "manage-error":
            return await self._manage(lc, acc)
        if lc.status == "start":
            await self.tg.start_qr(lc)
            await asyncio.sleep(1.5)
        return self._connect(lc)

    def _connect(self, lc) -> Response:
        t, c = e(lc.token), e(lc.csrf)
        err = f'<div class="box err">{e(lc.error)}</div>' if lc.error else ""
        refresh = ""
        if lc.status == "qr":
            refresh = '<meta http-equiv="refresh" content="4">'
            if lc.qr_url:
                svg = segno.make(lc.qr_url, error="m").svg_inline(scale=6, dark="#111", light="#fff")
                step = f"""<p><b>So geht's:</b> Telegram auf dem Handy oeffnen &rarr; <i>Einstellungen</i> &rarr;
<i>Geraete</i> &rarr; <i>Geraet verbinden</i> und diesen Code scannen.</p>
<div style="text-align:center;margin:16px 0">{svg}</div>
<p class="muted">Der Code erneuert sich automatisch. Diese Seite aktualisiert sich von selbst.</p>
<p class="muted">Du bist gerade am Handy? <a href="{e(lc.qr_url)}">Hier in Telegram bestaetigen</a> oder
unten mit Telefonnummer anmelden.</p>"""
            else:
                step = "<p>QR-Code wird erzeugt …</p>"
        elif lc.status == "password":
            step = f"""<p>Dein Telegram-Konto hat ein <b>Zwei-Faktor-Passwort</b>.</p>
<form method="post" action="/tg/{t}/password"><input type="hidden" name="csrf" value="{c}">
<label for="pw">Telegram-Passwort (Cloud-Passwort)</label><input id="pw" name="password" type="password" required
autocomplete="off"><div class="row"><button class="primary">Anmelden</button></div></form>"""
        elif lc.status == "code":
            step = f"""<p>Telegram hat dir einen Code geschickt (in der Telegram-App, Chat „Telegram“).</p>
<form method="post" action="/tg/{t}/code"><input type="hidden" name="csrf" value="{c}">
<label for="code">Code</label><input id="code" name="code" type="text" inputmode="numeric" required
autocomplete="one-time-code"><div class="row"><button class="primary">Bestaetigen</button></div></form>"""
        else:
            step = f"""<form method="post" action="/tg/{t}/restart"><input type="hidden" name="csrf" value="{c}">
<div class="row"><button class="primary">QR-Code anzeigen</button></div></form>"""
        phone = "" if lc.status in ("password", "code") else f"""<details style="margin-top:14px"><summary>Mit
Telefonnummer anmelden</summary><form method="post" action="/tg/{t}/phone"><input type="hidden" name="csrf"
value="{c}"><label for="phone">Telefonnummer</label><input id="phone" name="phone" type="tel" placeholder="+49 …"
required autocomplete="tel"><div class="row"><button>Code anfordern</button></div></form></details>"""
        body = f"""<h1>Telegram verbinden</h1>
<p class="muted">Fuer <b>{e(lc.email)}</b> · danach waehlst du, welche Gruppen dein Assistent lesen darf.</p>
{err}<div class="card">{step}{phone}</div>
<div class="card"><p class="muted">Die Bruecke meldet sich wie ein weiteres Geraet an (sichtbar in Telegram unter
<i>Geraete</i> als „LMU-Bruecke“, dort jederzeit beendbar). Sie liest nur freigegebene Gruppen und Kanaele, nie private
Chats, und sendet nichts. Die Sitzung wird verschluesselt gespeichert.</p></div>"""
        return page(self.cfg, "Telegram verbinden", body, head_extra=refresh)

    async def _manage(self, lc, acc: dict, notice: str = "") -> Response:
        t, c = e(lc.token), e(lc.csrf)
        try:
            dialogs = await self.tg.dialogs(lc)
        except TgError as ex:
            return page(self.cfg, "Telegram", f'<h1>Telegram</h1><div class="box err">{e(ex)}</div>')
        allowed = {r["chat_id"] for r in self.store.tg_chats(lc.email)}
        rows = "".join(
            f'<label class="check"><input type="checkbox" name="chat" value="{d["chat_id"]}"'
            f'{" checked" if d["chat_id"] in allowed else ""}><span><b>{e(d["title"])}</b> '
            f'<span class="muted">· {e(d["kind"])}{" · " + str(d["members"]) + " Mitglieder" if d["members"] else ""}'
            f'</span></span></label>' for d in dialogs) or '<p class="muted">Keine Gruppen oder Kanaele gefunden.</p>'
        ok = f'<div class="box ok">{e(notice)}</div>' if notice else ""
        body = f"""<h1>Telegram-Gruppen freigeben</h1>
<p>Verbunden als <b>{e(acc["name"])}</b> ({e(lc.email)}).</p>{ok}
<div class="card"><p>Hake an, welche <b>Gruppen und Kanaele</b> deine Assistenten lesen duerfen (komplette Historie,
Suche, Dateien). Private Chats werden nie angeboten.</p>
<form method="post" action="/tg/{t}/chats"><input type="hidden" name="csrf" value="{c}">{rows}
<div class="row"><button class="primary">Freigaben speichern</button></div></form></div>
<div class="card"><h2>Telegram trennen</h2><p class="muted">Beendet die Sitzung der Bruecke bei Telegram und loescht
alle Freigaben.</p><form method="post" action="/tg/{t}/unlink"><input type="hidden" name="csrf" value="{c}">
<button class="danger">Telegram trennen</button></form></div>"""
        return page(self.cfg, "Telegram-Gruppen", body)

    async def restart(self, request: Request) -> Response:
        lc, _ = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        lc.status, lc.error = "start", ""
        return RedirectResponse(f"/tg/{lc.token}", 303)

    async def phone(self, request: Request) -> Response:
        lc, form = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        await self.tg.send_code(lc, str(form.get("phone", "")))
        return self._connect(lc)

    async def code(self, request: Request) -> Response:
        lc, form = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        await self.tg.submit_code(lc, str(form.get("code", "")))
        return RedirectResponse(f"/tg/{lc.token}", 303)

    async def password(self, request: Request) -> Response:
        lc, form = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        await self.tg.submit_password(lc, str(form.get("password", "")))
        return RedirectResponse(f"/tg/{lc.token}", 303)

    async def chats(self, request: Request) -> Response:
        lc, form = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        ids = []
        for v in form.getlist("chat"):
            try:
                ids.append(int(v))
            except ValueError:
                pass
        if not lc.dialogs:
            await self.tg.dialogs(lc)
        n = self.tg.save_selection(lc, ids)
        acc = self.tg.account(lc.email, lc.key)
        return await self._manage(lc, acc, f"Gespeichert: {n} Gruppe(n)/Kanal/Kanaele freigegeben.")

    async def unlink(self, request: Request) -> Response:
        lc, _ = await self._form(request, request.path_params["token"])
        if not lc:
            return self._expired()
        await self.tg.unlink(lc)
        lc.status = "start"
        return page(self.cfg, "Telegram getrennt", """<h1>Telegram getrennt</h1><div class="card"><p>Die Sitzung wurde
bei Telegram beendet und alle Freigaben geloescht.</p></div>""")

    async def from_konto(self, request: Request) -> Response:
        """Aus 'Mein Konto': LMU-Passwort erneut eingeben -> persoenlicher Telegram-Link."""
        sess, form = await self.web._csrf_ok(request)
        if not sess:
            return RedirectResponse("/konto", 303)
        acct, err = await self.web.check_login(request, sess["email"], str(form.get("kennung", "")),
                                               str(form.get("password", "")))
        if err:
            return page(self.cfg, "Telegram", f'<h1>Telegram</h1><div class="box err">{e(err)}</div>'
                                              '<p><a href="/konto">Zurueck</a></p>', 400)
        key = await asyncio.to_thread(self.tg.key_for, sess["email"], str(form.get("password", "")), True)
        return RedirectResponse(self.tg.create_link(sess["email"], key), 303)
