"""Konfiguration. Nicht-geheime Einstellungen kommen aus /etc/lmu-mail-mcp/config.toml.

Es gibt bewusst keine globalen Zugangsdaten: Jede Person meldet sich mit ihrem
eigenen LMU-Konto an, das Passwort wird nur verschluesselt (Schluessel im Token
des Clients) abgelegt.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_PATH = Path(os.environ.get("LMU_MAIL_CONFIG", "/etc/lmu-mail-mcp/config.toml"))

SCOPE_READ = "mail:read"
SCOPE_ORGANIZE = "mail:organize"
SCOPE_SEND = "mail:send"
SCOPE_OC_BOOK = "oc:book"
ALL_SCOPES = [SCOPE_READ, SCOPE_ORGANIZE, SCOPE_SEND, SCOPE_OC_BOOK]
SCOPE_LABELS = {
    SCOPE_READ: "E-Mails und Ordner lesen und durchsuchen; im OC der Medizin Stundenplan, Kurse, Unterlagen und "
                "eigene Noten lesen (ueber dein LRZ-VPN, das der Dienst dafuer mit deinen Zugangsdaten einrichtet); Med.Moodle "
                "lesen (Kurse, Materialien, Foren, Aufgaben, Bewertungen); von dir freigegebene Telegram-Gruppen lesen",
    SCOPE_ORGANIZE: "E-Mails markieren, verschieben, in den Papierkorb legen, Ordner anlegen, Entwuerfe speichern",
    SCOPE_SEND: "E-Mails in deinem Namen versenden, beantworten und weiterleiten",
    SCOPE_OC_BOOK: "Im OC der Medizin Kurse in deinem Namen buchen und Buchungen stornieren (immer erst Vorschau)",
}


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    # Platzhalter: {email}, {kennung}
    imap_user_candidates: tuple[str, ...]
    smtp_user_candidates: tuple[str, ...]
    requires_kennung: bool


PROFILES: dict[str, Profile] = {
    # Quelle: LRZ "Mailservice fuer Studierende der LMU Muenchen (CampusLMU)"
    "student": Profile(
        key="student",
        label="Studierende (@campus.lmu.de, LRZ-Mailserver)",
        imap_host="studlmu.lrz.de",
        imap_port=993,
        smtp_host="postout.lrz.de",
        smtp_port=587,
        imap_user_candidates=("{email}", "{kennung}"),
        smtp_user_candidates=("{email}", "{kennung}"),
        requires_kennung=False,
    ),
    # Quelle: LRZ "Thunderbird und andere IMAP-Clients" (Exchange)
    "staff": Profile(
        key="staff",
        label="Beschaeftigte (@lmu.de, LRZ-Exchange)",
        imap_host="xmail.mwn.de",
        imap_port=993,
        smtp_host="postout.lrz.de",
        smtp_port=587,
        imap_user_candidates=("ads\\{kennung}",),
        smtp_user_candidates=("{kennung}",),
        requires_kennung=True,
    ),
}


def profile_for_email(email: str) -> Profile | None:
    domain = email.rsplit("@", 1)[-1].lower().strip()
    if domain == "campus.lmu.de":
        return PROFILES["student"]
    if domain in ("lmu.de", "uni-muenchen.de") or domain.endswith(".lmu.de") or domain.endswith(".uni-muenchen.de"):
        return PROFILES["staff"]
    return None


@dataclass
class Limits:
    send_per_hour: int = 20
    send_per_day: int = 100
    max_recipients: int = 20
    max_attachment_mb: int = 10
    access_token_ttl_s: int = 3600
    refresh_token_ttl_days: int = 90
    api_key_ttl_days: int = 365
    audit_retention_days: int = 30
    login_failures_per_ip_15min: int = 10
    login_failures_per_email_15min: int = 5


@dataclass
class Config:
    public_url: str = "https://lmu-mail.alexanderfesl.com"
    listen_host: str = "127.0.0.1"
    listen_port: int = 8095
    db_path: str = "/var/lib/lmu-mail-mcp/state.db"
    service_name: str = "LMU-Mail-Bruecke"
    operator_name: str = ""
    operator_address: str = ""
    operator_contact: str = ""
    enable_staff: bool = False
    allowed_emails: list[str] = field(default_factory=list)  # leer = alle erlaubten Domains
    # Betreiber-Dashboard (studi./admin): Nutzung, Feedback, Wuensche, KI-Kosten - nur diese Adressen
    admin_emails: list[str] = field(default_factory=lambda: ["fesl.al@campus.lmu.de"])
    # Stundenplan (OC der Medizinischen Fakultaet) ueber das LRZ-eduVPN des jeweiligen Nutzers
    enable_calendar: bool = True
    eduvpn_profile: str = "lmu-split-wg_wireguard+udp"
    calendar_cache_minutes: int = 30
    calendar_max_parallel: int = 3
    # Weiterer OC-Zugriff (Kurse, Unterlagen, Noten, Seiten; Buchen mit Recht oc:book)
    enable_oc: bool = True
    oc_bookings_per_day: int = 10
    # Med.Moodle (nur lesend, Anmeldung wie die Moodle-App, kein VPN)
    enable_moodle: bool = True
    moodle_url: str = "https://www.med.moodle.elearning.lmu.de"
    wissen_db_path: str = "/var/lib/lmu-mail-mcp/wissen.db"
    # Telegram (eigenes Konto, nur lesend; API-Zugang in /etc/lmu-mail-mcp/telegram.json)
    enable_telegram: bool = True
    # Datei-Downloads (OC/Moodle): Link im Arbeitsspeicher, kurz gueltig
    download_link_minutes: int = 30
    download_max_mb: int = 60
    download_inline_max_mb: int = 8
    # KI-Antworten (Web, Claude-API; Schluessel in /etc/lmu-mail-mcp/anthropic.json)
    enable_ai: bool = True
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "low"           # Uebersicht soll schnell kommen
    ai_daily_limit: int = 40         # Antworten pro Person und Tag (Cache-Treffer zaehlen nicht)
    ai_web_search: bool = True       # KI darf einmal auf LMU-/Amts-Seiten im Web suchen, wenn die Quellen nicht reichen
    # Kursvideos (LMU Opencast/LMUcast): Transkripte fuer alle angemeldeten Personen; erstellt vom Dienst
    # lmu-video-worker. Messung 2026-12-21 (4 vCPU EPYC 9354P, keine GPU): large-v3-turbo int8 greedy 0,38 x Echtzeit,
    # medium int8 beam 5 0,91 x Echtzeit (und schlechter) -> Standard turbo.
    enable_video: bool = True
    video_db_path: str = "/var/lib/lmu-mail-mcp/video.db"
    video_work_dir: str = "/var/lib/lmu-mail-mcp/video-work"
    video_inbox_dir: str = "/var/lib/lmu-mail-mcp/video-eingang"   # Videos mit Anmeldung (opencast.py), bis transkribiert
    video_inbox_max_gb: float = 25.0
    video_models_dir: str = "/var/lib/lmu-mail-mcp/models/whisper"
    video_backend: str = "local"            # local (faster-whisper) | openai (Schluessel in /etc/lmu-mail-mcp/openai.json)
    video_model: str = "large-v3-turbo"
    video_compute_type: str = "int8"
    video_threads: int = 4
    video_beam_size: int = 1
    video_openai_model: str = "whisper-1"   # liefert Segmente mit Zeitstempeln; gpt-4o-*-transcribe nur grob
    video_max_downloads: int = 2
    video_realtime_factor: float = 0.4      # Schaetzwert fuer die ETA, bis eigene Messwerte vorliegen
    video_requests_per_day: int = 40        # Einzel-Transkripte, die eine Person pro Tag anstossen kann
    video_courses_per_day: int = 5          # ganze Kurse pro Person und Tag
    # Folien aus Vorlesungsvideos (Standbild + Texterkennung je Folienwechsel) und Bilder aus Moodle-Dateien
    enable_slides: bool = True
    video_slides_dir: str = "/var/lib/lmu-mail-mcp/video-folien"
    enable_media: bool = True
    media_db_path: str = "/var/lib/lmu-mail-mcp/medien.db"
    media_cache_dir: str = "/var/lib/lmu-mail-mcp/moodle-dateien"   # Moodle-Dateien (Seitenansicht, Download)
    media_images_dir: str = "/var/lib/lmu-mail-mcp/datei-bilder"
    media_cache_max_gb: float = 40.0
    media_ocr_images: bool = True           # Text in eingebetteten Bildern lesen (tesseract)
    limits: Limits = field(default_factory=Limits)

    @property
    def mcp_url(self) -> str:
        return self.public_url.rstrip("/") + "/mcp"

    @property
    def hostname(self) -> str:
        return self.public_url.split("://", 1)[-1].split("/", 1)[0]

    def profile_allowed(self, profile: Profile) -> bool:
        return profile.key == "student" or (profile.key == "staff" and self.enable_staff)

    def email_allowed(self, email: str) -> bool:
        if not self.allowed_emails:
            return True
        return email.lower() in {e.lower() for e in self.allowed_emails}


def load_config(path: Path = CONFIG_PATH) -> Config:
    cfg = Config()
    if path.exists():
        data = tomllib.loads(path.read_text())
        limits = data.pop("limits", {}) or {}
        for k, v in data.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        for k, v in limits.items():
            if hasattr(cfg.limits, k):
                setattr(cfg.limits, k, v)
    return cfg
