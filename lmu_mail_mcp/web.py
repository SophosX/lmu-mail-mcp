"""Web-Oberflaeche: Anmeldeseite fuer OAuth (/connect), Selbstverwaltung (/konto), Infoseiten."""

from __future__ import annotations

import datetime as dt
import html
import time
from typing import TYPE_CHECKING
from urllib.parse import quote

import anyio
from mcp.server.auth.provider import construct_redirect_uri
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import mailbox as mb
from .config import ALL_SCOPES, SCOPE_LABELS, SCOPE_READ, SCOPE_SEND, Config, profile_for_email

if TYPE_CHECKING:
    from .oauth import LmuOAuthProvider
    from .store import Store

e = html.escape
COOKIE = "lmsess"

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--muted:#5b6475;--line:#dfe3ea;--accent:#1f5fbf;--accent-fg:#fff;
--warn-bg:#fff6e0;--warn-line:#e9c46a;--err-bg:#fdecec;--err-line:#e5a0a0;--ok-bg:#eaf6ee;--ok-line:#9fd1ae;--code:#eef1f5}
@media (prefers-color-scheme:dark){:root{--bg:#12151b;--card:#1b2029;--fg:#e6e9ef;--muted:#9aa3b2;--line:#2c3340;
--accent:#6ea2f5;--accent-fg:#0d1117;--warn-bg:#2f2814;--warn-line:#7a6326;--err-bg:#361c1c;--err-line:#7a3a3a;
--ok-bg:#16301f;--ok-line:#2f6b42;--code:#232a35}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,
"Segoe UI",Roboto,sans-serif}main{max-width:760px;margin:0 auto;padding:28px 16px 60px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:22px;margin:16px 0}
h1{font-size:1.5rem;margin:.2em 0 .4em}h2{font-size:1.15rem;margin:1.2em 0 .5em}p{margin:.5em 0}
.muted{color:var(--muted);font-size:.92rem}label{display:block;font-weight:600;margin:14px 0 4px}
input[type=text],input[type=email],input[type=password],select{width:100%;padding:10px 12px;border:1px solid var(--line);
border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
.check{display:flex;gap:10px;align-items:flex-start;font-weight:400;margin:10px 0}.check input{margin-top:5px}
button{font:inherit;padding:10px 18px;border-radius:8px;border:1px solid var(--line);background:var(--card);
color:var(--fg);cursor:pointer}button.primary{background:var(--accent);color:var(--accent-fg);border-color:var(--accent)}
button.danger{border-color:var(--err-line)}.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}
.box{border-radius:8px;padding:12px 14px;margin:12px 0;border:1px solid}.warn{background:var(--warn-bg);
border-color:var(--warn-line)}.err{background:var(--err-bg);border-color:var(--err-line)}.ok{background:var(--ok-bg);
border-color:var(--ok-line)}code,pre{background:var(--code);border-radius:6px;padding:2px 6px;font-size:.9em;
word-break:break-all}pre{padding:12px;white-space:pre-wrap}table{width:100%;border-collapse:collapse;font-size:.92rem}
td,th{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}
a{color:var(--accent)}footer{margin-top:30px;font-size:.85rem;color:var(--muted)}
"""


def page(cfg: Config, title: str, body: str, status: int = 200, cookies: list[tuple[str, str, int]] | None = None,
         head_extra: str = "") -> HTMLResponse:
    doc = f"""<!doctype html><html lang="de"><head><meta charset="utf-8">{head_extra}
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{e(title)} – {e(cfg.service_name)}</title><style>{CSS}</style></head><body><main>
{body}
<footer>{e(cfg.service_name)} ist <b>kein offizielles Angebot</b> der LMU München oder des LRZ. ·
<a href="/">Start</a> · <a href="/konto">Mein Konto</a> · <a href="/datenschutz">Datenschutz</a> ·
<a href="/impressum">Impressum</a></footer></main></body></html>"""
    resp = HTMLResponse(doc, status_code=status, headers=SECURITY_HEADERS)
    secure = cfg.public_url.startswith("https://")
    for name, value, max_age in cookies or []:
        resp.set_cookie(name, value, max_age=max_age, httponly=True, secure=secure, samesite="lax", path="/")
    return resp


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _ts(t: float | None) -> str:
    if not t:
        return "–"
    return dt.datetime.fromtimestamp(t).strftime("%d.%m.%Y %H:%M")


def scope_checkboxes(defaults: set[str]) -> str:
    out = []
    for s in ALL_SCOPES:
        dis = " checked disabled" if s == SCOPE_READ else (" checked" if s in defaults else "")
        hidden = f'<input type="hidden" name="scope" value="{s}">' if s == SCOPE_READ else ""
        out.append(f'<label class="check"><input type="checkbox" name="scope" value="{s}"{dis}>{hidden}'
                   f'<span><b>{e(s)}</b> – {e(SCOPE_LABELS[s])}</span></label>')
    return "\n".join(out)


def login_fields(email: str = "", kennung: str = "") -> str:
    return f"""
<label for="email">LMU-E-Mail-Adresse</label>
<input id="email" name="email" type="email" required autocomplete="username" value="{e(email)}"
 placeholder="vorname.nachname@campus.lmu.de">
<label for="kennung">LMU-/LRZ-Kennung <span class="muted">(nur Beschaeftigte noetig; Studierende leer lassen)</span></label>
<input id="kennung" name="kennung" type="text" autocomplete="off" value="{e(kennung)}" placeholder="z. B. ab12cde">
<label for="password">Passwort</label>
<input id="password" name="password" type="password" required autocomplete="current-password">
<p class="muted">Das Passwort wird nur verschluesselt gespeichert. Den Schluessel dazu erhaelt ausschliesslich
der verbundene Dienst (im Token). Ohne dieses Token kann niemand – auch nicht der Betreiber anhand der Datenbank –
das Passwort lesen.</p>"""


class Web:
    def __init__(self, cfg: Config, store: Store, provider: LmuOAuthProvider):
        self.cfg = cfg
        self.store = store
        self.provider = provider

    # ------------------------------------------------------------------ Login
    async def check_login(self, request: Request, email: str, kennung: str, password: str
                          ) -> tuple[dict | None, str | None]:
        """Liefert (Kontodaten, None) oder (None, Fehlermeldung)."""
        email = (email or "").strip().lower()
        ip = client_ip(request)
        lim = self.cfg.limits
        if (self.store.login_failures(ip=ip) >= lim.login_failures_per_ip_15min
                or self.store.login_failures(email=email) >= lim.login_failures_per_email_15min):
            return None, "Zu viele Fehlversuche. Bitte 15 Minuten warten (schuetzt auch dein LMU-Konto vor Sperrung)."
        profile = profile_for_email(email)
        if profile is None:
            return None, "Nur LMU-Adressen (@campus.lmu.de) werden unterstuetzt."
        if not self.cfg.profile_allowed(profile):
            return None, ("Postfaecher von Beschaeftigten (@lmu.de) sind derzeit nicht freigeschaltet. Dienstliche "
                          "E-Mails duerfen laut LMU nicht an private Dienste weitergegeben werden.")
        if not self.cfg.email_allowed(email) or self.store.is_blocked(email):
            return None, "Diese Adresse ist fuer den Dienst nicht freigeschaltet."
        if not password:
            return None, "Bitte Passwort eingeben."
        if profile.requires_kennung and not kennung.strip():
            return None, "Fuer Exchange-Postfaecher (Beschaeftigte) wird die Kennung benoetigt."
        try:
            imap_user, smtp_user, sender = await anyio.to_thread.run_sync(
                lambda: mb.verify_credentials(profile, email, kennung, password))
        except mb.AuthFailed as ex:
            self.store.record_login_failure(ip, email)
            self.store.audit(email=email, grant_id=None, client=ip, action="login_failed", ok=False)
            return None, str(ex)
        except Exception:
            return None, "Der LRZ-Mailserver ist gerade nicht erreichbar. Bitte spaeter erneut versuchen."
        return {"email": email, "profile": profile.key, "imap_user": imap_user, "smtp_user": smtp_user,
                "sender_name": sender, "password": password}, None

    # ------------------------------------------------------------------ Seiten
    async def home(self, request: Request) -> Response:
        u = e(self.cfg.mcp_url)
        body = f"""
<h1>{e(self.cfg.service_name)}</h1>
<p>Verbinde dein <b>LMU-Postfach</b> (@campus.lmu.de) mit KI-Assistenten wie Claude, ChatGPT oder eigenen Agenten.
Die Assistenten koennen dann – mit den Rechten, die du festlegst – E-Mails lesen, durchsuchen, ordnen, beantworten
und versenden. Technisch ist das ein <a href="https://modelcontextprotocol.io">MCP-Server</a>.</p>
<div class="card"><h2>Server-Adresse</h2><pre>{u}</pre>
<p class="muted">Authentifizierung per OAuth (du meldest dich beim Verbinden mit deinem LMU-Konto an) oder per
persoenlichem API-Schluessel aus <a href="/konto">Mein Konto</a>.</p></div>
<div class="card"><h2>So verbindest du deinen Assistenten</h2>
<p><b>Claude (claude.ai / Desktop / Mobile):</b> Einstellungen → Konnektoren → Benutzerdefinierten Konnektor
hinzufuegen → Adresse oben eintragen → Verbinden → mit LMU-Konto anmelden.</p>
<p><b>ChatGPT:</b> Einstellungen → Apps &amp; Konnektoren (ggf. Entwicklermodus aktivieren) → Neuen Konnektor anlegen →
Adresse oben, Authentifizierung „OAuth“.</p>
<p><b>Claude Code:</b></p><pre>claude mcp add --transport http lmu-mail {u}</pre>
<p class="muted">Danach in Claude Code <code>/mcp</code> aufrufen und anmelden. Alternativ mit API-Schluessel:</p>
<pre>claude mcp add --transport http lmu-mail {u} --header "Authorization: Bearer DEIN_SCHLUESSEL"</pre>
<p><b>Andere Agenten (n8n, eigene Skripte, ...):</b> MCP „Streamable HTTP“ mit Header
<code>Authorization: Bearer DEIN_SCHLUESSEL</code>.</p></div>
<div class="card"><h2>Sicherheit</h2><ul>
<li>Dein Passwort wird nur verschluesselt gespeichert; der Schluessel steckt im Token des verbundenen Dienstes.</li>
<li>Du bestimmst pro Verbindung, ob nur gelesen, auch geordnet oder auch versendet werden darf.</li>
<li>Endgueltiges Loeschen ist nicht moeglich – Nachrichten landen hoechstens im Papierkorb.</li>
<li>Versandlimit: {self.cfg.limits.send_per_hour} E-Mails pro Stunde, {self.cfg.limits.send_per_day} pro Tag.</li>
<li>In <a href="/konto">Mein Konto</a> siehst du alle Verbindungen und Zugriffe und kannst sie jederzeit widerrufen.</li>
</ul></div>"""
        return page(self.cfg, "Start", body)

    async def healthz(self, request: Request) -> Response:
        return JSONResponse({"status": "ok", "time": int(time.time())})

    # ------------------------------------------------------------------ OAuth-Anmeldung
    def _connect_form(self, req: str, client_name: str, redirect_host: str, error: str | None = None,
                      email: str = "", kennung: str = "", scopes: set[str] | None = None) -> str:
        err = f'<div class="box err">{e(error)}</div>' if error else ""
        scopes = scopes if scopes is not None else {SCOPE_READ, "mail:organize"}
        return f"""
<h1>Postfach verbinden</h1>
<div class="card">
<p><b>{e(client_name)}</b> moechte auf dein LMU-Postfach zugreifen.</p>
<div class="box warn">Nach der Anmeldung geht es weiter zu <b>{e(redirect_host)}</b>. Bestaetige nur, wenn du diese
Verbindung gerade selbst in deinem KI-Assistenten gestartet hast.</div>
{err}
<form method="post" action="/connect">
<input type="hidden" name="req" value="{e(req)}">
{login_fields(email, kennung)}
<h2>Berechtigungen</h2>
{scope_checkboxes(scopes)}
<label class="check"><input type="checkbox" name="consent" value="yes" required><span>Ich habe die
<a href="/datenschutz" target="_blank">Datenschutzhinweise</a> gelesen. Mir ist bewusst, dass Inhalte meiner E-Mails
(auch von Dritten) an den verbundenen KI-Dienst uebertragen und dort nach dessen Bedingungen verarbeitet werden.</span>
</label>
<div class="row"><button class="primary" name="action" value="allow">Anmelden &amp; erlauben</button>
<button name="action" value="deny" formnovalidate>Ablehnen</button></div>
</form></div>"""

    async def _pending_ctx(self, req: str):
        row = self.store.get_pending(req) if req else None
        if not row:
            return None
        client = await self.provider.get_client(row["client_id"])
        if not client:
            return None
        from mcp.server.auth.provider import AuthorizationParams
        params = AuthorizationParams.model_validate_json(row["params_json"])
        host = str(params.redirect_uri).split("://", 1)[-1].split("/", 1)[0]
        return row, client, params, host

    async def connect_get(self, request: Request) -> Response:
        ctx = await self._pending_ctx(request.query_params.get("req", ""))
        if not ctx:
            return page(self.cfg, "Abgelaufen", '<div class="card"><h1>Anfrage abgelaufen</h1><p>Bitte die Verbindung '
                        'im KI-Assistenten erneut starten.</p></div>', 400)
        row, client, params, host = ctx
        return page(self.cfg, "Postfach verbinden",
                    self._connect_form(row["id"], client.client_name or "Ein KI-Dienst", host))

    async def connect_post(self, request: Request) -> Response:
        form = await request.form()
        req = str(form.get("req", ""))
        ctx = await self._pending_ctx(req)
        if not ctx:
            return page(self.cfg, "Abgelaufen", '<div class="card"><h1>Anfrage abgelaufen</h1><p>Bitte die Verbindung '
                        'im KI-Assistenten erneut starten.</p></div>', 400)
        row, client, params, host = ctx
        if form.get("action") == "deny":
            self.store.delete_pending(req)
            return RedirectResponse(construct_redirect_uri(str(params.redirect_uri), error="access_denied",
                                                           state=params.state), 302)
        email, kennung = str(form.get("email", "")), str(form.get("kennung", ""))
        scopes = {s for s in form.getlist("scope") if s in ALL_SCOPES} | {SCOPE_READ}
        name = client.client_name or "Ein KI-Dienst"
        if form.get("consent") != "yes":
            return page(self.cfg, "Postfach verbinden", self._connect_form(
                req, name, host, "Bitte die Datenschutzhinweise bestaetigen.", email, kennung, scopes), 400)
        acct, err = await self.check_login(request, email, kennung, str(form.get("password", "")))
        if err or not acct:
            return page(self.cfg, "Postfach verbinden",
                        self._connect_form(req, name, host, err, email, kennung, scopes), 400)
        ordered = [s for s in ALL_SCOPES if s in scopes]
        grant_id, data_key = self.store.create_grant(
            email=acct["email"], profile=acct["profile"], imap_user=acct["imap_user"], smtp_user=acct["smtp_user"],
            sender_name=acct["sender_name"], password=acct["password"], kind="oauth", client_id=client.client_id,
            label=f"{name} ({host})", scopes=ordered)
        code, _ = self.provider.issue_code(pending_params_json=row["params_json"], client_id=client.client_id,
                                           grant_id=grant_id, data_key=data_key, scopes=ordered)
        self.store.delete_pending(req)
        self.store.audit(email=acct["email"], grant_id=grant_id, client=name, action="oauth_connected",
                         detail={"scopes": ordered, "redirect_host": host})
        return RedirectResponse(construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state), 302)

    # ------------------------------------------------------------------ Konto
    def _session(self, request: Request):
        return self.store.get_session(request.cookies.get(COOKIE))

    def _login_page(self, error: str | None = None, email: str = "", status: int = 200) -> Response:
        err = f'<div class="box err">{e(error)}</div>' if error else ""
        return page(self.cfg, "Anmelden", f"""<h1>Mein Konto</h1><div class="card">
<p>Melde dich mit deinem LMU-Konto an, um deine Verbindungen zu verwalten, Zugriffe einzusehen oder einen
API-Schluessel zu erstellen.</p>{err}
<form method="post" action="/konto/login">{login_fields(email)}
<div class="row"><button class="primary">Anmelden</button></div></form></div>""", status)

    async def konto(self, request: Request) -> Response:
        sess = self._session(request)
        if not sess:
            return self._login_page()
        email, csrf = sess["email"], sess["csrf"]
        grants = self.store.list_grants(email)
        rows = "".join(
            f"<tr><td><b>{e(g.label)}</b><br><span class='muted'>{'API-Schluessel' if g.kind == 'apikey' else 'OAuth'}"
            f" · erstellt {_ts(g.created)} · zuletzt genutzt {_ts(g.last_used)}"
            f"{' · gueltig bis ' + _ts(g.expires) if g.expires else ''}</span></td>"
            f"<td>{'<br>'.join(e(s) for s in g.scopes)}</td>"
            f"<td><form method='post' action='/konto/revoke'><input type='hidden' name='csrf' value='{e(csrf)}'>"
            f"<input type='hidden' name='grant' value='{e(g.id)}'><button class='danger'>Widerrufen</button></form></td></tr>"
            for g in grants) or "<tr><td colspan=3 class='muted'>Keine aktiven Verbindungen.</td></tr>"
        audit = "".join(
            f"<tr><td>{_ts(a['ts'])}</td><td>{e(a['client'] or '')}</td><td>{e(a['action'])}</td>"
            f"<td class='muted'>{e((a['detail'] or '')[:160])}</td><td>{'✓' if a['ok'] else '✗'}</td></tr>"
            for a in self.store.audit_entries(email, 100)) or "<tr><td colspan=5 class='muted'>Noch keine Zugriffe.</td></tr>"
        body = f"""<h1>Mein Konto</h1><p>Angemeldet als <b>{e(email)}</b>.
<form method="post" action="/konto/logout" style="display:inline"><input type="hidden" name="csrf" value="{e(csrf)}">
<button>Abmelden</button></form></p>
<div class="card"><h2>Verbindungen</h2><table><tr><th>Dienst</th><th>Rechte</th><th></th></tr>{rows}</table></div>
<div class="card"><h2>API-Schluessel erstellen</h2>
<p class="muted">Fuer Agenten ohne OAuth (n8n, Skripte, Claude Code mit Header). Der Schluessel wird nur einmal
angezeigt. Zum Verschluesseln wird dein Passwort noch einmal benoetigt.</p>
<form method="post" action="/konto/apikey"><input type="hidden" name="csrf" value="{e(csrf)}">
<label for="label">Bezeichnung</label><input id="label" name="label" type="text" required maxlength="60"
 placeholder="z. B. Mein n8n-Agent">
<input type="hidden" name="email" value="{e(email)}">
<label for="kennung">Kennung <span class="muted">(nur Beschaeftigte)</span></label>
<input id="kennung" name="kennung" type="text" autocomplete="off">
<label for="password">Passwort</label><input id="password" name="password" type="password" required
 autocomplete="current-password">
<label for="days">Gueltigkeit</label><select id="days" name="days"><option value="30">30 Tage</option>
<option value="90" selected>90 Tage</option><option value="365">1 Jahr</option></select>
<h2>Berechtigungen</h2>{scope_checkboxes({SCOPE_READ, 'mail:organize'})}
<div class="row"><button class="primary">Schluessel erstellen</button></div></form></div>
<div class="card"><h2>Telegram</h2><p class="muted">Eigenes Telegram verbinden und festlegen, welche Gruppen deine
Assistenten lesen duerfen. Zum Verschluesseln wird dein LMU-Passwort noch einmal benoetigt.</p>
<form method="post" action="/konto/telegram"><input type="hidden" name="csrf" value="{e(csrf)}">
<label for="tgpw">LMU-Passwort</label><input id="tgpw" name="password" type="password" required
 autocomplete="current-password"><div class="row"><button class="primary">Telegram verbinden / Gruppen verwalten</button></div>
</form></div>
<div class="card"><h2>Letzte Zugriffe</h2><p class="muted">Protokoll ohne E-Mail-Inhalte, {self.cfg.limits.audit_retention_days}
Tage aufbewahrt.</p><table><tr><th>Zeit</th><th>Dienst</th><th>Aktion</th><th>Details</th><th></th></tr>{audit}</table></div>
<div class="card"><h2>Alle Daten loeschen</h2><p>Widerruft alle Verbindungen und loescht alle zu dir gespeicherten Daten
(verschluesselte Zugangsdaten, Protokoll). Dein Postfach selbst bleibt unveraendert.</p>
<form method="post" action="/konto/delete"><input type="hidden" name="csrf" value="{e(csrf)}">
<button class="danger">Alles loeschen</button></form></div>"""
        return page(self.cfg, "Mein Konto", body)

    async def konto_login(self, request: Request) -> Response:
        form = await request.form()
        email = str(form.get("email", ""))
        acct, err = await self.check_login(request, email, str(form.get("kennung", "")), str(form.get("password", "")))
        if err or not acct:
            return self._login_page(err, email, 400)
        sid, _ = self.store.create_session(acct["email"])
        self.store.audit(email=acct["email"], grant_id=None, client="Portal", action="portal_login")
        resp = RedirectResponse("/konto", 303)
        resp.set_cookie(COOKIE, sid, max_age=1800, httponly=True, secure=self.cfg.public_url.startswith("https://"),
                        samesite="lax", path="/")
        return resp

    async def _csrf_ok(self, request: Request):
        sess = self._session(request)
        form = await request.form()
        if not sess or form.get("csrf") != sess["csrf"]:
            return None, form
        return sess, form

    async def konto_logout(self, request: Request) -> Response:
        sess, _ = await self._csrf_ok(request)
        if sess:
            self.store.delete_session(request.cookies.get(COOKIE, ""))
        resp = RedirectResponse("/konto", 303)
        resp.delete_cookie(COOKIE, path="/")
        return resp

    async def konto_revoke(self, request: Request) -> Response:
        sess, form = await self._csrf_ok(request)
        if not sess:
            return RedirectResponse("/konto", 303)
        g = self.store.get_grant(str(form.get("grant", "")))
        if g and g.email == sess["email"]:
            self.store.delete_grant(g.id)
            self.store.audit(email=g.email, grant_id=g.id, client="Portal", action="revoked", detail=g.label)
        return RedirectResponse("/konto", 303)

    async def konto_delete(self, request: Request) -> Response:
        sess, _ = await self._csrf_ok(request)
        if not sess:
            return RedirectResponse("/konto", 303)
        n = self.store.delete_user(sess["email"])
        resp = page(self.cfg, "Geloescht", f'<div class="card"><h1>Daten geloescht</h1><p>{n} Verbindung(en) widerrufen, '
                    'alle gespeicherten Daten entfernt.</p></div>')
        resp.delete_cookie(COOKIE, path="/")
        return resp

    async def konto_apikey(self, request: Request) -> Response:
        sess, form = await self._csrf_ok(request)
        if not sess:
            return RedirectResponse("/konto", 303)
        acct, err = await self.check_login(request, sess["email"], str(form.get("kennung", "")),
                                           str(form.get("password", "")))
        if err or not acct:
            return page(self.cfg, "Fehler", f'<div class="card"><div class="box err">{e(err or "Fehler")}</div>'
                        '<p><a href="/konto">Zurueck</a></p></div>', 400)
        scopes = [s for s in ALL_SCOPES if s in set(form.getlist("scope")) | {SCOPE_READ}]
        try:
            days = max(1, min(int(str(form.get("days", "90"))), 365))
        except ValueError:
            days = 90
        label = (str(form.get("label", "")).strip() or "API-Schluessel")[:60]
        key = create_api_key(self.store, acct, label, scopes, days)
        self.store.audit(email=acct["email"], grant_id=None, client="Portal", action="apikey_created",
                         detail={"label": label, "scopes": scopes, "days": days})
        u = e(self.cfg.mcp_url)
        return page(self.cfg, "API-Schluessel", f"""<h1>API-Schluessel erstellt</h1><div class="card">
<div class="box ok">Kopiere den Schluessel jetzt – er wird <b>nicht noch einmal</b> angezeigt.</div>
<pre>{e(key)}</pre><p>Rechte: {', '.join(e(s) for s in scopes)} · gueltig {days} Tage</p>
<h2>Beispiel Claude Code</h2><pre>claude mcp add --transport http lmu-mail {u} --header "Authorization: Bearer {e(key)}"</pre>
<h2>Beispiel generisch</h2><pre>URL: {u}
Header: Authorization: Bearer {e(key)}</pre>
<p><a href="/konto">Zurueck zu Mein Konto</a></p></div>""")

    # ------------------------------------------------------------------ Rechtliches
    async def datenschutz(self, request: Request) -> Response:
        op = self._operator_html()
        lim = self.cfg.limits
        body = f"""<h1>Datenschutzhinweise</h1><div class="card">
<h2>Verantwortlich</h2>{op}
<h2>Was dieser Dienst tut</h2>
<p>Der Dienst verbindet dein LMU-Postfach mit KI-Assistenten deiner Wahl. Er greift per IMAP/SMTP auf die
Mailserver des LRZ zu – nur dann, wenn ein von dir verbundener Assistent eine Aktion ausfuehrt.</p>
<h2>Campusportal der Medizin (OC): Stundenplan, Kurse, Unterlagen, Noten, Buchungen</h2>
<p>Auf Anfrage deines Assistenten liest der Dienst deinen Stundenplan aus dem Campusportal der Medizinischen
Fakultaet (OC). Das OC ist nur aus dem Muenchner Wissenschaftsnetz erreichbar. Deshalb meldet sich der Dienst mit
deinen LMU-Zugangsdaten im VPN-Portal des LRZ an, legt dort eine VPN-Konfiguration mit dem Namen
„LMU-Bruecke …“ an (90 Tage gueltig, du siehst und loeschst sie unter
<a href="https://lmu.eduvpn.lrz.de">lmu.eduvpn.lrz.de</a>) und baut darueber nur fuer die Sekunden des Abrufs einen
Tunnel auf. Ueber den Tunnel meldet er sich im OC an und liest deinen persoenlichen iCal-Link aus. VPN-Konfiguration
und iCal-Link werden wie das Passwort verschluesselt gespeichert; die Termine werden nur bis zu
{self.cfg.calendar_cache_minutes} Minuten im Arbeitsspeicher gehalten. Das LRZ erlaubt nur wenige aktive
VPN-Konfigurationen pro Person; der Dienst loescht deshalb seine eigenen veralteten Konfigurationen selbst.</p>
<p>Auf dieselbe Weise liest der Dienst auf Anfrage deines Assistenten weitere OC-Inhalte: deine Kurse, die
Buchungsliste, Kursseiten und deren Unterlagen sowie deine veroeffentlichten Klausurergebnisse. Ergebnislisten mit
Matrikelnummern werden vor der Weitergabe gefiltert: Dein Assistent erhaelt nur deine eigene Zeile und allgemeine
Angaben (z. B. Notenschluessel), nie die Ergebnisse anderer Studierender. Dafuer wird deine Matrikelnummer zu deiner
E-Mail-Adresse gespeichert. Die OC-Sitzung wird bis zu 20 Minuten im Arbeitsspeicher gehalten. Kurse bucht oder
storniert der Dienst nur mit dem gesonderten Recht <b>oc:book</b> und erst nach einer Vorschau und deiner Bestaetigung
im Assistenten; hoechstens {self.cfg.oc_bookings_per_day} Buchungen pro Tag.</p>
<h2>Med.Moodle</h2>
<p>Auf Anfrage deines Assistenten liest der Dienst Med.Moodle (Kurse, Materialien, Foren, Aufgaben, Bewertungen,
Termine). Dazu meldet er sich mit deinen LMU-Zugangsdaten so an wie die offizielle Moodle-App und erhaelt ein
App-Token, das wie dein Passwort verschluesselt gespeichert wird. Du siehst und widerrufst es in Med.Moodle unter
Profil &rarr; Sicherheitsschluessel. Der Dienst nutzt nur Lesefunktionen; Teilnehmerlisten anderer Personen ruft er
nicht ab.</p>
<h2>Telegram</h2>
<p>Wenn du es selbst einrichtest, meldet sich der Dienst mit deinem Telegram-Konto als weiteres Geraet an (QR-Code oder
Telefonnummer + Code; sichtbar in Telegram unter <i>Geraete</i> als „LMU-Bruecke“ und dort jederzeit beendbar). Die
Sitzung wird mit einem aus deinem LMU-Passwort abgeleiteten Schluessel (scrypt) verschluesselt gespeichert. Deine
Assistenten koennen nur die Gruppen und Kanaele lesen, die du auf der Telegram-Seite freigibst (Verlauf, Suche,
Dateien); private Chats werden nie angeboten, gesendet wird nichts. Nachrichten werden nicht gespeichert, sondern bei
Bedarf direkt bei Telegram abgerufen. Bitte beachte: Was dein Assistent liest, enthaelt Nachrichten anderer
Gruppenmitglieder und geht an den jeweiligen KI-Anbieter.</p>
<h2>Wissenssuche Medizinstudium</h2>
<p>Der Dienst haelt eine Suchdatenbank mit oeffentlichen Seiten und PDFs rund ums Medizinstudium (Fakultaet, MeCuM+,
LMU, Fachschaft, IMPP, Landespruefungsamt, Approbationsordnung, PJ-Portal, Studierendenwerk; taeglich aktualisiert).
Zusaetzlich werden Infoseiten des OC (nur fuer Personen mit OC-Zugang sichtbar) und Inhalte der Med.Moodle-Kurse
(nur fuer in diesem Kurs Eingeschriebene sichtbar) mit dem Zugang der jeweils suchenden Person indexiert; dafuer
bleiben deren Zugangsdaten waehrend der Indexierung im Arbeitsspeicher. Treffer werden beim Oeffnen live bei der
Quelle geprueft. Suchbegriffe werden nicht protokolliert.</p>
<h2>Datei-Downloads</h2>
<p>Moechtest du eine Datei aus OC, Med.Moodle oder einen E-Mail-Anhang selbst haben, laedt der Dienst sie auf Anfrage deines Assistenten
und erzeugt einen geheimen Download-Link. Die Datei liegt nur im Arbeitsspeicher, der Link gilt
{self.cfg.download_link_minutes} Minuten und hoechstens 5 Abrufe. Dateien mit Daten anderer Studierender werden nie
direkt an den Assistenten uebergeben, nur als Link fuer dich.</p>
<h2>Welche Daten gespeichert werden</h2><ul>
<li><b>Zugangsdaten:</b> E-Mail-Adresse, Benutzername und Passwort (bei Nutzung des Stundenplans zusaetzlich
VPN-Konfiguration und iCal-Link). Das Passwort wird mit AES-256-GCM
verschluesselt; der Schluessel ist ausschliesslich in den Tokens des verbundenen Dienstes enthalten (Tokens selbst
speichern wir nur als Hash). Mit Widerruf der Verbindung wird alles geloescht.</li>
<li><b>Zugriffsprotokoll:</b> Zeitpunkt, verbundener Dienst, Art der Aktion und Metadaten wie Ordnername oder Anzahl
Nachrichten/Empfaenger – <b>keine</b> E-Mail-Inhalte, Betreffzeilen oder Adressen von Empfaengern.
Aufbewahrung {lim.audit_retention_days} Tage.</li>
<li><b>Fehlgeschlagene Anmeldungen:</b> IP-Adresse und E-Mail-Adresse, 24 Stunden (Schutz vor Passwort-Raten).</li>
<li><b>Server-Logs:</b> Der Webserver protokolliert Zugriffe (IP-Adresse, Zeit, aufgerufene Adresse).</li>
</ul>
<h2>Keine Speicherung von E-Mail-Inhalten</h2><p>E-Mails werden nur bei einer Anfrage vom LRZ geladen und direkt an
den anfragenden Assistenten weitergegeben; der Dienst speichert keine Inhalte.</p>
<h2>Weitergabe an KI-Dienste</h2><p>Die Inhalte, die dein Assistent abruft, werden an den jeweiligen Anbieter (z. B.
Anthropic, OpenAI) uebertragen und dort nach dessen Datenschutzbestimmungen verarbeitet – ggf. auch ausserhalb der EU.
Das betrifft auch personenbezogene Daten Dritter, die dir geschrieben haben. Bitte pruefe, ob das fuer deine
E-Mails zulaessig ist.</p>
<h2>Deine Rechte</h2><p>Unter <a href="/konto">Mein Konto</a> kannst du Verbindungen widerrufen, das Zugriffsprotokoll
einsehen und alle Daten loeschen. Es gelten die Rechte aus Art. 15–21 DSGVO; Beschwerden an die zustaendige
Aufsichtsbehoerde (in Bayern: BayLDA).</p>
<h2>Hosting</h2><p>Server in der EU (Hostinger), TLS-verschluesselte Verbindungen (Let’s Encrypt).</p>
</div>"""
        return page(self.cfg, "Datenschutz", body)

    async def impressum(self, request: Request) -> Response:
        return page(self.cfg, "Impressum", f'<h1>Impressum</h1><div class="card">{self._operator_html()}</div>')

    def _operator_html(self) -> str:
        c = self.cfg
        if not c.operator_name:
            return '<p class="muted">Betreiberangaben werden derzeit ergaenzt.</p>'
        parts = [f"<b>{e(c.operator_name)}</b>"]
        if c.operator_address:
            parts.append(e(c.operator_address).replace("\n", "<br>"))
        if c.operator_contact:
            parts.append(f"Kontakt: <a href='mailto:{quote(c.operator_contact)}'>{e(c.operator_contact)}</a>")
        return "<p>" + "<br>".join(parts) + "</p>"


def create_api_key(store: Store, acct: dict, label: str, scopes: list[str], days: int) -> str:
    from . import crypto
    expires = time.time() + days * 86400
    grant_id, data_key = store.create_grant(
        email=acct["email"], profile=acct["profile"], imap_user=acct["imap_user"], smtp_user=acct["smtp_user"],
        sender_name=acct.get("sender_name"), password=acct["password"], kind="apikey", client_id=None, label=label,
        scopes=scopes, expires=expires)
    key = crypto.new_token("lmk_")
    store.add_token(key, grant_id, "apikey", data_key, expires, {"scopes": scopes})
    return key
