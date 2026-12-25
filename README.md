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

### Kursvideos: Transkripte (`video.py`, `video_worker.py`, seit 2026-12-21)
Moodle-Kurse verlinken Vorlesungsaufzeichnungen als URL-Aktivitaet oder im Text von Labels/Seiten:
`cast.itunes.uni-muenchen.de/clips/<code>/vod/online.html` (302 -> `opencast.lmu.de/!v/:<uuid>`),
`cast.itunes.uni-muenchen.de/vod/clips/<code>/<datei>.mp4` und Tobira-Links `opencast.lmu.de/!v/<key>`. Aufgeloest wird
ueber Tobira-GraphQL (`opencast.lmu.de/graphql`, ohne Login; nicht oeffentliche Videos -> `no_access`, dann mit Anmeldung, s. u.). Tools:
`video_liste(course_id)`, `video_transkript(cmid|url, format=text|segments, search, max_chars, offset, download)`,
`video_kurs_transkribieren(course_id)`. Fehlt ein Transkript, wird es eingereiht (Einzelanfrage Prioritaet 10, Kurs 0),
die Antwort nennt Status und geschaetzte Fertigstellung. **Sichtbarkeit:** alle angemeldeten Personen der Bruecke
(Betreiber-Entscheidung 2026-12-21), nicht oeffentlich im Web; `video_liste` faellt ohne eigenen Moodle-Zugriff auf
den zuletzt von jemandem gelesenen Kursstand zurueck. In `lmu_suche` als scope `video` (Abschnitte a ~2,5 min,
URL = Videoseite mit `?t=12m30s`, das versteht Tobira).

Datenbank `/var/lib/lmu-mail-mcp/video.db`: `videos` (Metadaten + Warteschlange: queued/running/done/failed/no_access,
Phase download/ready/transcribe, Fortschritt, Fehlversuche mit Backoff 5 min/30 min/2 h), `links` (Kurs, cmid, Name,
Themenblock, Folien-Module fuers Vokabular), `url_map`, `transcripts` (Segmente, Text mit [mm:ss], VTT, Prompt,
Modell, Laufzeit, Kosten). Pro opencast-ID nur ein Transkript.

Dienst `lmu-video-worker.service` (User lmumail, nice 19, SCHED_BATCH, Platte idle, max 4 GB): hoechstens 2 Downloads
gleichzeitig (kleinste mp4, Range-Fortsetzung, Backoff), ffmpeg -> 16 kHz Mono, dann ein Video nach dem anderen.
Standard lokal **faster-whisper large-v3-turbo int8, greedy, 4 Threads** (gemessen auf den 4 vCPU EPYC 9354P ohne GPU:
0,38 x Echtzeit; medium int8 beam 5: 0,91 x Echtzeit und schlechter). Fachvokabular: `initial_prompt` (Videotitel,
Moodle-Name, Kurs, Thema) + `hotwords` (wirken in jedem 30-s-Fenster) aus den Folien-Modulen hinter dem Video im
selben Themenblock (Text aus der Wissensbasis, also nur, wenn der Kurs indexiert ist). Modell wird bei Bedarf geladen und
nach 10 min Leerlauf freigegeben. Alternative `video_backend = "openai"` (Schluessel `/etc/lmu-mail-mcp/openai.json`,
`{"api_key": "..."}`; whisper-1 mit Segmenten, Stuecke a 10 min als mp3, 0,006 USD/min) - derzeit nicht eingerichtet.
Einschalten/Abschalten: `enable_video` in config.toml.

**Nicht oeffentliche Videos** (`opencast.py`, seit 2026-12-25): `video_liste`/`video_transkript`/`video_folien` pruefen
`no_access`-Videos mit dem LMU-Login der Person (Shibboleth bei opencast.lmu.de, Sitzung 30 min nur im RAM). Darf sie das
Video sehen, wird es `access='login'` mit `read_group` (Pruefsumme der Opencast-Rechteliste). Der Worker hat keine
Zugangsdaten, deshalb laedt der **Server** eingereihte Videos waehrend/nach einer Anfrage in
`/var/lib/lmu-mail-mcp/video-eingang` (`videos.local`; Token je Datei 30 s gueltig, `video_inbox_max_gb` 25, mindestens
20 GB Platte bleiben frei); bleibt etwas offen (Neustart, Eingang voll), geht es beim naechsten Aufruf der Person weiter.
Der Worker loescht die Datei nach Transkript + Folien. Sichtbar nur fuer Personen, deren eigener Opencast-Zugang das Video
freigibt: Tabelle `video_access` (gehashte E-Mail, 30 Tage gueltig, wird vorher erneuert), Wissensbasis-Bereich
`video-login:<read_group>` statt `video`.

**Interaktive Lektionen (H5P, `h5p.py`, seit 2026-12-25)**: Fuer `mod_hvp` liefert die App-Schnittstelle nur den Titel.
`lmu_wissen_seite(url)` laedt den Inhalt ueber eine Web-Sitzung der Person (Text, Fragen mit richtigen Antworten, Videolinks;
Bilder als PDF fuer `datei_bilder`). Moodle zaehlt das als "angesehen", deshalb nie im Hintergrund-Index; 7 Tage gemerkt.
Videos, die in der Lektion selbst liegen, laufen als `h5p-<cmid>` durch dieselbe Transkript-Strecke wie Videos mit Anmeldung
(`video_transkript(cmid)`; geladen mit der Moodle-Sitzung einer eingeschriebenen Person, sichtbar fuer alle Nutzer).

**Folien aus Videos** (`medien.py`, seit 2026-12-21, Tool `video_folien(cmid|url, folie, at, search)`): Der Worker laedt
fuer Ton *und* Bild die Videospur um 1280 px (`pick_slide_track`), transkribiert und erkennt danach die Folienwechsel:
1 Bild/s als 160x90-Graustufen, Pixel mit staendiger Bewegung (eingeblendete Kamera, Filme) werden ausgeblendet, eine
Aenderung von > 3 % des Rests = neue Folie; Folien, die >= 3 s stehen, als JPEG (`/var/lib/lmu-mail-mcp/video-folien/
<oc_id>/fNNN.jpg`) plus Texterkennung (tesseract deu+eng, zwei Durchgaenge: normal + vergroessert schwarz-weiss fuer
Tabellen, nur Woerter mit Sicherheit >= 55). Aufbau-/Hervorhebungsschritte werden zusammengefasst, zurueckgeblaetterte
Folien bekommen mehrere Zeiten. Folientexte stehen in den Transkript-Abschnitten der Wissensbasis (dort, wo die Folie
zuerst erscheint). Tabelle `slides` in video.db; Videos, die vor der Folien-Funktion transkribiert wurden, holt der Worker
nach, wenn die Transkript-Warteschlange leer ist (angeforderte sofort). Gemessen: ~0,1 x Echtzeit (4-min-Video 25 s).
`enable_slides` in config.toml.

### Moodle fuer alle + Bilder aus Dateien (seit 2026-12-21)
**Sichtbarkeit:** Alle indexierten Moodle-Kurse sind fuer alle angemeldeten Personen durchsuchbar (`lmu_suche`,
`lmu_wissen_seite`, Download aus dem Zwischenspeicher) - Betreiber-Entscheidung 2026-12-21. Ausnahme Datenschutz:
Dokumente mit Daten anderer Studierender (`wissen.personal_data`: >= 5 verschiedene Matrikelnummern bzw. 7-9-stellige
Nummern am Zeilenanfang, oder >= 10 @campus-Adressen - z. B. Klausurergebnisse, Hoersaal-/Gruppeneinteilungen) liegen in
scope `moodle-privat:<id>` und bleiben bei den Eingeschriebenen. Beim Start ordnet `reclassify_moodle_private` den
Bestand neu ein. Fremde Kurse werden nicht live mit dem eigenen Zugang abgerufen (Stand des Index).

**Datei-Zwischenspeicher** (`medien.py`, `medien.db`, `/var/lib/lmu-mail-mcp/moodle-dateien/`, Obergrenze
`media_cache_max_gb` = 40): Der Moodle-Index legt geladene PDF-/Office-Dateien dort ab statt sie zu loeschen; fehlende
holt er bei spaeteren Laeufen nach (max_files je Lauf), ohne den Text neu zu erkennen. Alte Formate (.ppt/.pps/.doc/.rtf)
werden jetzt auch geladen. Der Worker (Thread `medien`, angeforderte sofort, Bestand nur ohne laufende Transkription)
wandelt Office-Dateien mit LibreOffice (`libreoffice-impress-nogui`, `-writer-nogui`) in PDF um, zieht eingebettete
Bilder heraus (>= 120 px, gleiche einmal, Logos auf >= 3 Seiten weg; `/var/lib/lmu-mail-mcp/datei-bilder/`), liest Text in
Bildern und schreibt je Datei `<datei-url>#medien` (kind `dateiinhalt`, Text der Altformate + Bildtexte) in die
Wissensbasis. Stuendlich `cleanup`: Dateien, deren Moodle-Eintrag weg ist, verschwinden samt Bildern.
**Studi-Drive und OC** (seit 2026-12-21 abends): Der Drive-Crawler (`crawl_drive`, Nachtlauf 04:30) legt geaenderte
Dateien nach der Texterkennung ebenfalls ab und laedt pro Lauf bis zu `DRIVE_MEDIA_PER_RUN` = 400 noch fehlende nach
(PDF/Office/Bilddateien per Download, Google Docs/Slides als PDF-Export, .ppt wird jetzt ueberhaupt erst gelesen);
`#medien`-Eintraege aus dem Drive: scope `public`, Quelle `medien:drive` (Lernmaterial, kein Altersabzug). OC-Info-PDFs
legt der OC-Indexer und der Live-Abruf ab (Stand = Pruefsumme; scope `oc`, Quelle `medien:oc`). Ausserhalb von Moodle
gibt es keinen privaten Bereich - Dateien mit Daten anderer Studierender werden dort gar nicht abgelegt.
Bilddateien (jpg/png/...) gelten als einseitiges Dokument: das Bild selbst (Seite 1 = Bild 1) plus Texterkennung.

Tool `datei_bilder(url, seite, bild, datei)`: Uebersicht (Seiten mit Ueberschrift, Bilder mit Bildtext), Seite als Bild
(pypdfium2, 1400 px) oder einzelnes Bild; `lmu_suche`-Treffer zeigen `images`/`slides`, wenn es Bilder gibt (Drive-
Dateien immer). Fehlt eine Datei im Zwischenspeicher, laedt das Tool sie selbst: eigener Moodle-Kurs ueber den Index,
Drive ueber die Drive API, OC-PDF ueber den Tunnel der Person.
`enable_media`, `media_ocr_images` in config.toml.

Rechte nachtraeglich aendern: `lmu-mail-admin set-scopes GRANT_ID [--scopes ...] --reason ...` (wird protokolliert).
Kein OC-Zugang (keine Medizin) -> Hinweis, neuer Versuch fruehestens nach 6 h. Schalter: `enable_calendar`.

## Betrieb
```bash
systemctl status lmu-mail-mcp            # Dienst (User lmumail, gehaertet)
journalctl -u lmu-mail-mcp -f
lmu-mail-admin stats | grants | audit -n 50 | revoke ID | block EMAIL | delete-user EMAIL
lmu-mail-admin create-key --email X@campus.lmu.de [--scopes mail:read,mail:organize] [--claude-code]
lmu-mail-admin health                     # Selbsttest; Timer lmu-mail-health.timer alle 15 min
systemctl status lmu-video-worker        # Video-Transkripte; journalctl -u lmu-video-worker -f
sudo -u lmumail /opt/lmu-mail-mcp/venv/bin/python -m lmu_mail_mcp.video_worker --status   # Warteschlange, Kosten
sudo -u lmumail /opt/lmu-mail-mcp/venv/bin/python -m lmu_mail_mcp.video_worker --enqueue URL [--priority 10]
sudo -u lmumail /opt/lmu-mail-mcp/venv/bin/python -m lmu_mail_mcp.video_worker --reindex  # Transkripte+Folien neu indexieren
sqlite3 -readonly /var/lib/lmu-mail-mcp/medien.db "select status, count(*) from files group by 1"   # Datei-Auswertung
```
Alarme (nur bei Statuswechsel): ntfy `https://ntfy.sustinerin.de/lmu-mail-alerts` (`/etc/lmu-mail-mcp/ntfy.json`).
Konfiguration: `/etc/lmu-mail-mcp/config.toml` (Vorlage `deploy/config.example.toml`), danach `systemctl restart lmu-mail-mcp`.
Backup: nicht noetig – DB enthaelt nur verschluesselte, ohnehin widerrufbare Verbindungen (Verlust = neu verbinden).

## Test
`tests/e2e_greenmail.py` – kompletter OAuth-Ablauf + alle Mail-Tools gegen GreenMail (Docker), Anleitung im Kopf der Datei.
`tests/test_kalender.py` – offline: iCal-Parser, Zeitfilter, WireGuard-/Portal-Parsing, Feed-URL-Pruefung.
`tests/test_kalender_teilen.py` – offline: geteilte Stundenplaene (Verschluesselung, Freigaben, Passwortwechsel).
`tests/test_opencast.py`, `tests/test_h5p.py` – offline: Videos mit Anmeldung (Zugriff je Person), H5P-Lektionen.
`tests/test_video.py` – offline: Video-Links, Kurs-Erkennung, Warteschlange, Vokabular, Formate, Index, Worker mit Test-mp4.

## Update
Root-Helfer bei Aenderung: `install -m 0755 deploy/lmu-wg-helper /usr/local/sbin/` (Units `deploy/lmu-wg-helper.socket`,
`deploy/lmu-wg-helper@.service` nach `/etc/systemd/system/`, `systemctl enable --now lmu-wg-helper.socket`;
braucht `wireguard-tools`).
Video-Worker: `install -m 0644 deploy/lmu-video-worker.service /etc/systemd/system/`, `systemctl daemon-reload`,
`systemctl enable --now lmu-video-worker`; braucht `ffmpeg` (apt) und `faster-whisper` im venv.
```bash
/opt/lmu-mail-mcp/venv/bin/pip install -r requirements.txt   # Versionen gepinnt
systemctl restart lmu-mail-mcp && lmu-mail-admin health
```
