# LMU-Mail-Bruecke

MCP-Server, ueber den **jede Person mit LMU-Postfach (@campus.lmu.de)** ihr eigenes Postfach mit
KI-Assistenten (claude.ai, ChatGPT, Claude Code, n8n, eigene Agenten) verbinden kann. Medizin-Studierende bekommen
zusaetzlich ihren **Stundenplan aus dem OC** (Campusportal der Medizinischen Fakultaet) - ohne eigene Einrichtung.
Oeffentlich: https://lmu-mail.alexanderfesl.com  ·  MCP-Endpunkt: `/mcp` (Streamable HTTP)

## Architektur
- `lmu_mail_mcp/server.py` – MCPServer (mcp 2.3) mit 52 Tools, stateless Streamable HTTP, uvicorn auf 127.0.0.1:8095
- `oauth.py` – eigener OAuth-2.1-Autorisierungsserver (DCR, PKCE, Refresh-Rotation, Widerruf) + API-Schluessel
- `web.py` – Anmeldeseite `/connect` (LMU-Login + Rechteauswahl), Portal `/konto`, `/datenschutz`, `/impressum`
- `mailbox.py` – IMAP/SMTP (Studierende: studlmu.lrz.de / postout.lrz.de; Beschaeftigte: xmail.mwn.de, standardmaessig AUS)
- `crypto.py` – LMU-Passwort AES-256-GCM-verschluesselt; Datenschluessel nur mit Client-Token (HKDF) entpackbar.
  DB-/Snapshot-Diebstahl allein verraet keine Passwoerter. Tokens nur als SHA-256 gespeichert.
- `store.py` – SQLite `/var/lib/lmu-mail-mcp/state.db` (Verbindungen, Tokens, Audit 30 Tage, Limits)

- `kalender.py` + `mwn.py` + Root-Helfer `deploy/lmu-wg-helper` – Stundenplan, siehe unten

Rechte (Scopes): `mail:read`, `mail:organize` (markieren/verschieben/Papierkorb/Ordner/Entwuerfe), `mail:send`.
Schutz: kein endgueltiges Loeschen, Versandlimit 20/h + 100/Tag, max. 20 Empfaenger, Sicherheitshinweis gegen
Prompt-Injection in jeder Lese-Antwort, Brute-Force-Sperre (5 Fehlversuche/15 min je Adresse), nginx-Rate-Limits.

## Stundenplan (OC) ueber das LRZ-VPN des jeweiligen Nutzers
Das OC (`www.oc.med.uni-muenchen.de`) ist nur aus dem MWN erreichbar (sonst 403). Pro Verbindung, nur waehrend einer
Tool-Anfrage (nur dann ist das Passwort entschluesselbar):
1. VPN-Zugang laden; fehlt er/laeuft er < 1 Tag ab: SAML-Login (lmuidp.lrz.de) im LRZ-eduVPN-Portal
   `lmu.eduvpn.lrz.de`, WireGuard-Konfiguration `LMU-Bruecke <Label> <grant-id[2:8]>` anlegen (90 Tage). **LRZ-Limit:
   max. 3 aktive manuelle Konfigurationen/Person** -> vorher eigene alte (gleiche Kennung) und verwaiste
   (Verbindung existiert nicht mehr) loeschen, notfalls die aelteste andere Bruecken-Konfiguration; fremde nie.
2. `lmu-wg-helper` (root, socket-aktiviert `/run/lmu-wg-helper.sock`, nur Gruppe lmumail) baut `lmuwg-<8hex>` auf:
   Adresse `noprefixroute`, Route nur in eigener Tabelle 51000+, `ip rule from <tunnel-ip>` (pref 5100). Nur Sockets,
   die sich an die Tunnel-IP binden, laufen durchs VPN - Rest des Servers unberuehrt. Abbau direkt nach dem Abruf;
   Verwaistes > 10 min raeumt der Helfer selbst auf. Eingaben streng geprueft (Endpoint nur `*.lrz.de`).
3. iCal-Feed laden; Link unbekannt/ungueltig -> SAML-Login (login.lmu.de, inkl. Zwischenseite "Recovery-Adresse")
   im OC durch den Tunnel, Link aus `#ical_feed_url` auf `/de/oc_event/scheduler`.
4. Termine 30 min im RAM; VPN-Konfig + Feed-Link AES-GCM mit dem Datenschluessel der Verbindung in Tabelle `calendars`.
Tools: `list_calendar_events`, `search_calendar_events`, `calendar_status` (Scope `mail:read`). Ersteinrichtung ~10-20 s.

### Geteilte Stundenplaene (`kalender_teilen.py`, seit 2026-12-16)
Eine Person kann ihren Stundenplan mit einer anderen teilen (Alexander <-> Peter). Weil nur die eigene Person ihren
Stundenplan laden kann, gibt es eine **verschluesselte Kopie**: Bei jedem eigenen Abruf (Bot, studi., Kalender-Relay)
legt der Dienst die Termine fuer jede lesende Person ab, verschluesselt mit deren X25519-Schluessel (ECIES: X25519 +
HKDF-SHA256 + AES-256-GCM, Tabelle `calendar_snapshots`). Der private Schluessel der lesenden Person liegt mit ihrem
Personenschluessel verschluesselt (`user_secrets` `kal_share_sk`), der oeffentliche in `prefs` (`kal_share_pk`); er
entsteht beim ersten eigenen Stundenplan-Abruf oder bei `shared_calendar_events`. Geteilt werden nur Datum, Uhrzeit,
Titel, Ort, Status (keine Beschreibungen/Zoom-Links). Stand = letzter eigener Abruf der teilenden Person (`as_of`).
Tool `shared_calendar_events(person, start_date, end_date, text)`; `calendar_status` zeigt die Freigaben.
Freigaben nur durch den Betreiber: `lmu-mail-admin calendar-share --owner A --viewer B [--name N]`,
`calendar-unshare`, `calendar-shares` (jeweils im Audit). `delete-user` entfernt Freigaben und Kopien.

### Weiterer OC-Zugriff (`oc.py`, gemeinsamer Tunnel-Zugang `zugang.py`)
OC-Sitzung (Cookies) pro Verbindung 20 min im RAM, Passwort nur zum (Neu-)Login waehrend einer Anfrage.
Lesen (`mail:read`): `oc_list_my_courses` (/de/oc_event/course_list), `oc_list_bookable_courses` (/de/oc_event/tree_book),
`oc_get_course` (/de/node/ID + /resource), `oc_read_resource` (/oc_event/resource/download/ID; PDF/DOCX/PPTX -> Text),
`oc_exam_results` (Aushaenge in Ergebnis-/Klausurkursen), `oc_read_page` (beliebige /de/-Seite, Aktionspfade gesperrt).
**Ergebnislisten mit Matrikelnummern werden gefiltert** (nur eigene Zeile + Kopf/Notenschluessel); Matrikelnummer
in Tabelle `profiles` je E-Mail. Buchen/Stornieren (`oc:book`): POST `/de/event/book|unbook/ID` wie der Button im
OC; immer Vorschau (confirm=false), max. `oc_bookings_per_day`; Kurse mit Zusatzformular nur im Browser.
### Med.Moodle (`moodle.py`, nur lesend, kein VPN)
Token wie die Moodle-App: `/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=X&urlscheme=moodlemobile`
-> Shibboleth (lmuidp.lrz.de) -> Redirect `moodlemobile://token=base64(md5(wwwroot+passport):::token:::privat)`.
Token verschluesselt in Tabelle `secrets` (name `moodle`), bei `invalidtoken` einmal neu. REST
`/webservice/rest/server.php` (450 Funktionen). Tools: `moodle_list_courses`, `moodle_course_contents`,
`moodle_read_file` (pluginfile -> webservice/pluginfile + token; gleicher Matrikel-Filter), `moodle_forum_discussions`,
`moodle_discussion_posts`, `moodle_assignments`, `moodle_grades`, `moodle_upcoming` (limitnum max 50), `moodle_call`
(nur `*_get_*`/`*_search_*`, Personenlisten gesperrt). Schalter `enable_moodle`, `moodle_url`.

### Datei-Downloads (`downloads.py`)
`oc_download_resource`, `moodle_download_file`, `download_attachment` (Mail-Anhaenge): nur wenn der Nutzer die Datei selbst will (Lesen = *_read_*).
Datei im RAM (max. 300 MB gesamt), Link `/dl/<token_urlsafe(32)>` 30 min / 5 Abrufe, Abruf wird protokolliert
(`download_fetched`). `include_file=true` bettet bis `download_inline_max_mb` als EmbeddedResource ein - nicht bei
Dateien mit Matrikelnummern-Listen (nur Link + Warnung). Max. Dateigroesse `download_max_mb`.

### Telegram (`telegram.py`, `tgweb.py`; eigenes Konto, nur lesend)
API-Zugang der App einmalig in `/etc/lmu-mail-mcp/telegram.json` (`{"api_id": 123, "api_hash": "..."}`, root:lmumail
640; von my.telegram.org). Verbinden: Tool `telegram_manage` oder Mein Konto -> persoenlicher Link `/tg/<token>`
(30 min): QR-Login (Telethon `qr_login`, Seite laedt sich alle 4 s neu, kein JS wegen CSP) oder Telefon+Code, ggf. 2FA.
Danach Gruppen/Kanaele anhaken (Tabelle `tg_chats` mit Peer-Daten); private Chats nie, Freigaben NUR per Webseite.
StringSession verschluesselt mit scrypt(LMU-Passwort, Salz) in `tg_accounts` -> fuer alle Verbindungen der Person
nutzbar, LMU-Passwortwechsel = neu verbinden. Client je Person 10 min im RAM (receive_updates=False,
flood_sleep_threshold=20). Tools: `telegram_manage`, `telegram_list_chats`, `telegram_get_messages` (Paging),
`telegram_search_messages`, `telegram_read_file`, `telegram_download_file`. Geraet heisst "LMU-Bruecke (Server)".

### Wissenssuche (`wissen.py`, DB `/var/lib/lmu-mail-mcp/wissen.db`, SQLite FTS5)
Drei Ebenen, eine Suche (`lmu_suche`): scope `public` (Quellen in `deploy/wissen_quellen.json`, Crawler
`python -m lmu_mail_mcp.wissen crawl [quelle]`, Timer `lmu-wissen-crawl.timer` taeglich 04:30, robots.txt, 1 req/s/Host),
scope `oc` (OC-Infoseiten + PDFs via Tunnel einer Person mit OC-Zugang, Flag `oc_ok`; Kursseiten ausgeschlossen;
taeglich bei Nutzung), scope `moodle:<kurs>` (Struktur, Seiten, Foren, Dateien; nur fuer Eingeschriebene; alle 6 h bei
Nutzung, nur geaenderte Dateien). Hintergrund-Jobs halten Zugangsdaten nur fuer ihre Dauer im RAM.
Aktualitaet: `lmu_suche` prueft die Top-Web-Treffer live (304/200/404), `lmu_wissen_seite` holt jedes Dokument beim
Oeffnen live (Web direkt, OC via Tunnel, Moodle via API); weggefallene Seiten werden entfernt. Treffer tragen
`document_date` (PDF-Metadaten/Last-Modified) und `last_checked`. Nicht enthalten: Pruefungsamt-Portal (Bot-Schutz),
MMRS (nur MWN). Tools: `lmu_suche`, `lmu_wissen_seite`, `lmu_wissen_quellen`.
Grosse Dateien: Downloads gestreamt in eine Temp-Datei (`mwn.stream_to_tempfile`, bis 150 MB), Text direkt aus der
Datei (`oc.extract_document_file`). Moodle-Ressourcen (`mod/resource`) speichern den Dateitext im eigenen Eintrag.
Bild-PDFs (< 40 Zeichen/Seite) bekommen Texterkennung: tesseract deu+eng (apt `tesseract-ocr-deu`), 1 Thread, nice 10,
eine Erkennung je Prozess; live 45 s, Index 15 min/Datei (Moodle 30 min/Kurslauf, Drive 90 min/Nacht), Text mit
`[Texterkennung (OCR) ...]` markiert. Unvollstaendig erkannte Dateien holt der naechste Lauf nach.

### Semantische Suche (hybrid)
`lmu-embed.service` (`embedsvc.py`, 127.0.0.1:8096, User lmumail, nice 15, max 5 GB): Modell
intfloat/multilingual-e5-small (ONNX/FastEmbed, lokal, Cache /var/lib/lmu-mail-mcp/models), Abschnitte a 1400 Zeichen
(max. 80/Dokument, Altfragen 1/Frage) in Tabellen `emb_chunks`/`emb_state` der wissen.db, rechnet geaenderte Dokumente
laufend nach, Vektoren float16 im RAM. `hybrid.py`: FTS5 (Snowball-Stammformen, Stoppwoerter, Studien-Synonyme,
trennbare Verben) + Vektoren per Reciprocal Rank Fusion (ODER-Teiltreffer gewichtet 0.4, Vektoren 1.2); faellt der
Dienst aus, bleibt FTS. Altfragen in `lmu_suche` nur bei Aehnlichkeit >= 0.87. Messung: `tests/eval_wissen.py
[fts|hybrid]` (28 Fragen: Top-5 20 -> 28) und `tests/eval_wissen_gegenprobe.py` (12 neue Fragen: Top-5 9 -> 12).
Extraktion: trafilatura (HTML), pypdfium2 (PDF, Fallback pypdf).

### Altfragen (eigener Export, scope `altfragen:<email>`)
Import der Export-PDFs einer Person (Format "<Fach> – Altfragen (docsdocs)", Fragen "N. Text [Datum Semester]",
Optionen "A) …", richtige mit ✔, "Kommentar: …"): `wissen.import_altfragen(WissenDB(), "<ordner>", "<email>")` als User
lmumail (PDFs vorher nach /var/lib/lmu-mail-mcp/… kopieren). Sichtbar nur fuer die Person und ausdruecklich
Freigegebene: `WissenDB().share("altfragen:<owner>", "<email>")`. Tools `altfragen_suche`, `altfragen_faecher`;
in `lmu_suche` max. 3 Altfragen-Treffer. Kein Abruf bei docsdocs selbst (AGB: kein Scraping/eigene Clients).

Rechte nachtraeglich aendern: `lmu-mail-admin set-scopes GRANT_ID [--scopes ...] --reason ...` (wird protokolliert).
Kein OC-Zugang (keine Medizin) -> Hinweis, neuer Versuch fruehestens nach 6 h. Schalter: `enable_calendar`.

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
`tests/e2e_greenmail.py` – kompletter OAuth-Ablauf + alle Mail-Tools gegen GreenMail (Docker), Anleitung im Kopf der Datei.
`tests/test_kalender.py` – offline: iCal-Parser, Zeitfilter, WireGuard-/Portal-Parsing, Feed-URL-Pruefung.
`tests/test_kalender_teilen.py` – offline: geteilte Stundenplaene (Verschluesselung, Freigaben, Passwortwechsel).

## Update
Root-Helfer bei Aenderung: `install -m 0755 deploy/lmu-wg-helper /usr/local/sbin/` (Units `deploy/lmu-wg-helper.socket`,
`deploy/lmu-wg-helper@.service` nach `/etc/systemd/system/`, `systemctl enable --now lmu-wg-helper.socket`;
braucht `wireguard-tools`).
```bash
/opt/lmu-mail-mcp/venv/bin/pip install -r requirements.txt   # Versionen gepinnt
systemctl restart lmu-mail-mcp && lmu-mail-admin health
```
