# LMU-Mail-Bruecke

MCP-Server, ueber den **jede Person mit LMU-Postfach (@campus.lmu.de)** ihr eigenes Postfach mit
KI-Assistenten (claude.ai, ChatGPT, Claude Code, n8n, eigene Agenten) verbinden kann.
Oeffentlich: https://lmu-mail.alexanderfesl.com  ·  MCP-Endpunkt: `/mcp` (Streamable HTTP)

## Architektur
- `lmu_mail_mcp/server.py` – MCPServer (mcp 2.3) mit 18 Tools, stateless Streamable HTTP, uvicorn auf 127.0.0.1:8095
- `oauth.py` – eigener OAuth-2.1-Autorisierungsserver (DCR, PKCE, Refresh-Rotation, Widerruf) + API-Schluessel
- `web.py` – Anmeldeseite `/connect` (LMU-Login + Rechteauswahl), Portal `/konto`, `/datenschutz`, `/impressum`
- `mailbox.py` – IMAP/SMTP (Studierende: studlmu.lrz.de / postout.lrz.de; Beschaeftigte: xmail.mwn.de, standardmaessig AUS)
- `crypto.py` – LMU-Passwort AES-256-GCM-verschluesselt; Datenschluessel nur mit Client-Token (HKDF) entpackbar.
  DB-/Snapshot-Diebstahl allein verraet keine Passwoerter. Tokens nur als SHA-256 gespeichert.
- `store.py` – SQLite `/var/lib/lmu-mail-mcp/state.db` (Verbindungen, Tokens, Audit 30 Tage, Limits)

Rechte (Scopes): `mail:read`, `mail:organize` (markieren/verschieben/Papierkorb/Ordner/Entwuerfe), `mail:send`.
Schutz: kein endgueltiges Loeschen, Versandlimit 20/h + 100/Tag, max. 20 Empfaenger, Sicherheitshinweis gegen
Prompt-Injection in jeder Lese-Antwort, Brute-Force-Sperre (5 Fehlversuche/15 min je Adresse), nginx-Rate-Limits.

## Betrieb
```bash
systemctl status lmu-mail-mcp            # Dienst (User lmumail, gehaertet)
journalctl -u lmu-mail-mcp -f
lmu-mail-admin stats | grants | audit -n 50 | revoke ID | block EMAIL | delete-user EMAIL
lmu-mail-admin create-key --email X@campus.lmu.de [--scopes mail:read,mail:organize] [--claude-code]
lmu-mail-admin health                     # Selbsttest; Timer lmu-mail-health.timer alle 15 min
```
Alarme (nur bei Statuswechsel): ntfy `https://ntfy.sustinerin.de/lmu-mail-alerts` (`/etc/lmu-mail-mcp/ntfy.json`).
Konfiguration: `/etc/lmu-mail-mcp/config.toml` (Vorlage `deploy/config.example.toml`), danach `systemctl restart lmu-mail-mcp`.
Backup: nicht noetig – DB enthaelt nur verschluesselte, ohnehin widerrufbare Verbindungen (Verlust = neu verbinden).

## Test
`tests/e2e_greenmail.py` – kompletter OAuth-Ablauf + alle Tools gegen GreenMail (Docker), Anleitung im Kopf der Datei.

## Update
```bash
/opt/lmu-mail-mcp/venv/bin/pip install -r requirements.txt   # Versionen gepinnt
systemctl restart lmu-mail-mcp && lmu-mail-admin health
```
