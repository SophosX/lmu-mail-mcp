"""Zugang ins Muenchner Wissenschaftsnetz (MWN) pro Nutzer.

* ``Http``: kleiner HTTP-Client (urllib) mit Cookies; Anfragen an bestimmte Hosts werden an eine lokale
  Absender-Adresse gebunden - die Adresse des Nutzer-Tunnels - und laufen dadurch durch dessen VPN.
* ``saml_login``: folgt dem Shibboleth-Login der LMU (login.lmu.de, lmuidp.lrz.de) inkl. Zwischenseiten.
* ``create_vpn_config``: holt im LRZ-eduVPN-Portal mit den Zugangsdaten des Nutzers eine WireGuard-Konfiguration.
* ``tunnel``: baut ueber den Root-Helfer (lmu-wg-helper) kurz einen WireGuard-Tunnel auf und wieder ab.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import http.client
import http.cookiejar
import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from typing import Callable, Iterator

USER_AGENT = "LMU-Bruecke/1.1 (+https://lmu-mail.alexanderfesl.com)"
EDUVPN_PORTAL = "https://lmu.eduvpn.lrz.de/vpn-user-portal"
HELPER_SOCKET = "/run/lmu-wg-helper.sock"
MAX_BODY = 15 * 1024 * 1024
# Dateien, die nur gelesen (Text extrahiert) werden: werden gestreamt in eine temporaere Datei geschrieben,
# daher unabhaengig vom Arbeitsspeicher. Folien-PDFs sind wegen eingebetteter Bilder oft > 15 MB.
MAX_FILE = 150 * 1024 * 1024


def stream_to_tempfile(stream, max_bytes: int, suffix: str = "") -> str:
    """Antwort in 1-MB-Bloecken in eine temporaere Datei schreiben (nie ganz im Speicher). -> Pfad.
    Der Aufrufer loescht die Datei (os.unlink). Wirft MwnError, wenn max_bytes ueberschritten wird."""
    import os
    import tempfile
    fd, path = tempfile.mkstemp(prefix="lmu-dl-", suffix=suffix[-12:] if suffix else "")
    total = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise MwnError(f"Datei zu gross (max. {max_bytes // (1024 * 1024)} MB).")
                out.write(chunk)
    except BaseException:
        os.unlink(path)
        raise
    return path


class MwnError(Exception):
    """Fehler mit nutzerverstaendlicher Meldung."""


class LoginRejected(MwnError):
    pass


# --------------------------------------------------------------------------- HTTP
@dataclass
class Resp:
    status: int
    url: str
    text: str


class _BoundHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS ueber IPv4 mit fester Absender-Adresse (= Tunnel-Adresse)."""

    def __init__(self, *args, source_ip: str, **kwargs):
        super().__init__(*args, **kwargs)
        self._source_ip = source_ip

    def connect(self) -> None:
        infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        if not infos:
            raise OSError(f"keine IPv4-Adresse fuer {self.host}")
        sock = socket.create_connection((infos[0][4][0], self.port), self.timeout, (self._source_ip, 0))
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, bind: dict[str, str]):
        self._ctx = ssl.create_default_context()
        super().__init__(context=self._ctx)
        self._bind = bind

    def https_open(self, req):
        src = self._bind.get((req.host or "").split(":")[0].lower())
        if src:
            def factory(host, **kw):
                kw.pop("source_address", None)
                return _BoundHTTPSConnection(host, source_ip=src, **kw)
            return self.do_open(factory, req, context=self._ctx)
        return self.do_open(http.client.HTTPSConnection, req, context=self._ctx)


class Http:
    def __init__(self, bind: dict[str, str] | None = None, timeout: float = 30):
        self.jar = http.cookiejar.CookieJar()
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), _HTTPSHandler({k.lower(): v for k, v in (bind or {}).items()}))
        self.opener.addheaders = [("User-Agent", USER_AGENT), ("Accept-Language", "de-DE,de;q=0.9,en;q=0.5")]

    def request(self, method: str, url: str, data: dict | None = None, headers: dict | None = None) -> Resp:
        if not url.startswith("https://"):
            raise MwnError("Nur HTTPS-Adressen erlaubt.")
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                raw = r.read(MAX_BODY + 1)
                status, final = r.status, r.geturl()
                charset = r.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as ex:
            raw = ex.read(MAX_BODY + 1)
            status, final, charset = ex.code, ex.geturl(), ex.headers.get_content_charset() or "utf-8"
        if len(raw) > MAX_BODY:
            raise MwnError("Antwort zu gross.")
        return Resp(status, final, raw.decode(charset, errors="replace"))

    def download(self, url: str, max_bytes: int = MAX_BODY) -> tuple[int, str, str, str, bytes]:
        """-> (status, final_url, content_type, filename, data)"""
        if not url.startswith("https://"):
            raise MwnError("Nur HTTPS-Adressen erlaubt.")
        try:
            r = self.opener.open(urllib.request.Request(url), timeout=self.timeout)
        except urllib.error.HTTPError as ex:
            return ex.code, ex.geturl(), "", "", b""
        with r:
            data = r.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise MwnError(f"Datei zu gross (max. {max_bytes // (1024 * 1024)} MB).")
            cd = r.headers.get("Content-Disposition", "")
            m = re.search(r"filename\*=UTF-8''([^;]+)", cd) or re.search(r'filename="?([^";]+)"?', cd)
            name = urllib.parse.unquote(m.group(1)) if m else ""
            return r.status, r.geturl(), (r.headers.get_content_type() or ""), name, data

    def get(self, url: str, headers: dict | None = None) -> Resp:
        return self.request("GET", url, headers=headers)

    def post(self, url: str, data: dict, headers: dict | None = None) -> Resp:
        return self.request("POST", url, data=data, headers=headers)


# --------------------------------------------------------------------------- Shibboleth
class _Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms: list[dict] = []
        self._cur: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._cur = {"action": a.get("action") or "", "method": (a.get("method") or "get").lower(), "fields": []}
            self.forms.append(self._cur)
        elif tag in ("input", "button", "select", "textarea") and self._cur is not None and a.get("name"):
            self._cur["fields"].append((a["name"], a.get("value") or "", (a.get("type") or "text").lower()))

    def handle_endtag(self, tag):
        if tag == "form":
            self._cur = None


def _forms(text: str) -> list[dict]:
    p = _Forms()
    p.feed(text)
    return p.forms


def _title(text: str) -> str:
    m = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()[:80] if m else ""


def _idp_error(text: str) -> str:
    m = re.search(r'class="[^"]*(?:output--failure|form-error|alert-danger|error)[^"]*"[^>]*>(.*?)</', text, re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(m.group(1)))).strip()[:200] if m else ""


def saml_login(h: Http, r: Resp, user: str, password: str, done: Callable[[Resp], bool]) -> Resp:
    """Folgt dem LMU-Shibboleth-Ablauf ab Antwort ``r`` bis ``done(resp)`` zutrifft."""
    for _ in range(14):
        if done(r):
            return r
        form = None
        for f in _forms(r.text):
            names = [n for n, _v, _t in f["fields"]]
            if ("SAMLResponse" in names or "j_password" in names or "_shib_idp_consentOptions" in names
                    or any(n.startswith("shib_idp_ls") for n in names)):
                form = f
                break
        if form is None:
            # Zwischenseiten der LMU (z. B. "Wiederherstellungs-Adresse hinterlegen") mit Weiter-Link
            m = (re.search(r'href="([^"]*_eventId_proceed[^"]*)"', r.text)
                 or re.search(r'http-equiv="refresh"\s+content="\d+;\s*url=([^"]+)"', r.text, re.I))
            if m:
                r = h.get(urllib.parse.urljoin(r.url, html.unescape(m.group(1))))
                continue
            if re.search(r"one-time|einmal(?:passwort|code)|\btotp\b|zweiten faktor|second factor|authenticator",
                         r.text, re.I):
                raise MwnError("Der LMU-Login verlangt einen zweiten Faktor; das wird nicht unterstuetzt.")
            raise MwnError(f"Unerwartete Seite beim LMU-Login ({urllib.parse.urlsplit(r.url).hostname}: "
                           f"{_title(r.text) or r.status}).")
        names = [n for n, _v, _t in form["fields"]]
        data = {n: html.unescape(v) for n, v, t in form["fields"] if t not in ("submit", "button", "checkbox", "radio")}
        if "j_password" in names:
            data["j_username"] = user
            data["j_password"] = password
        if "_eventId_proceed" in names:
            data["_eventId_proceed"] = ""
        if "_shib_idp_consentOptions" in names:
            data["_shib_idp_consentOptions"] = "_shib_idp_rememberConsent"
        action = urllib.parse.urljoin(r.url, html.unescape(form["action"]) or r.url)
        r = h.post(action, data) if form["method"] == "post" else h.get(action + "?" + urllib.parse.urlencode(data))
        if "j_password" in names and any("j_password" in [n for n, _v, _t in f["fields"]] for f in _forms(r.text)):
            raise LoginRejected("LMU-Login abgelehnt" + (f": {_idp_error(r.text)}" if _idp_error(r.text) else
                                                         " (Kennung oder Passwort falsch?)"))
    raise MwnError("LMU-Login: zu viele Weiterleitungen.")


# --------------------------------------------------------------------------- eduVPN
@dataclass
class VpnConfig:
    private_key: str
    address: str
    peer_public_key: str
    endpoint: str
    allowed_ips: list[str]
    preshared_key: str | None
    expires: float

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, s: str) -> "VpnConfig":
        return cls(**json.loads(s))


def parse_wireguard(text: str, expires: float) -> VpnConfig:
    # Das Portal zeigt WireGuard-Konfigurationen als HTML-Seite (<pre>-Block + QR-Code) statt als Datei
    m = re.search(r"<pre[^>]*>(.*?\[Interface\].*?)</pre>", text, re.S | re.I)
    if m:
        text = html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))
    sec, vals = None, {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            sec = line.strip("[]").lower()
            continue
        if "=" in line and sec:
            k, v = line.split("=", 1)
            vals[(sec, k.strip().lower())] = v.strip()
    addr4 = next((a.strip() for a in vals.get(("interface", "address"), "").split(",")
                  if a.strip() and ipaddress.ip_interface(a.strip()).version == 4), None)
    need = [("interface", "privatekey"), ("peer", "publickey"), ("peer", "endpoint"), ("peer", "allowedips")]
    if not addr4 or any(k not in vals for k in need):
        raise MwnError("VPN-Konfiguration des LRZ unvollstaendig.")
    return VpnConfig(
        private_key=vals[("interface", "privatekey")], address=addr4,
        peer_public_key=vals[("peer", "publickey")], endpoint=vals[("peer", "endpoint")],
        allowed_ips=[a.strip() for a in vals[("peer", "allowedips")].split(",") if a.strip()],
        preshared_key=vals.get(("peer", "presharedkey")), expires=expires)


BRIDGE_PREFIX = "LMU-Bruecke"
_PORTAL_HEADERS = {"Sec-Fetch-Site": "same-origin", "Origin": "https://lmu.eduvpn.lrz.de",
                   "Referer": EDUVPN_PORTAL + "/home"}


def portal_configs(text: str) -> list[dict]:
    """Aktive manuelle Konfigurationen auf der Portal-Startseite: [{id, name}] (Reihenfolge wie im Portal)."""
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", text, re.S):
        cid = re.search(r'name="connectionId"\s+value="([^"]+)"', row)
        names = re.findall(r'<span title="([^"]*)"', row)
        if cid and len(names) >= 2:
            out.append({"id": html.unescape(cid.group(1)), "name": html.unescape(names[1])})
    return out


def bridge_tag(name: str) -> str | None:
    """Kennung der Bruecken-Verbindung am Ende des Konfigurationsnamens (nur bei eigenen Konfigurationen)."""
    if not name.startswith(BRIDGE_PREFIX + " "):
        return None
    return name.rsplit(" ", 1)[-1]


def _portal_login(user: str, password: str) -> tuple[Http, Resp]:
    h = Http()
    r = h.get(EDUVPN_PORTAL + "/home")
    r = saml_login(h, r, user, password, lambda x: x.url.startswith(EDUVPN_PORTAL) and "SAMLResponse" not in x.text)
    if r.status != 200 or "add_config" not in r.text and "delete_config" not in r.text:
        raise MwnError("Das LRZ-VPN-Portal bietet fuer dieses Konto keinen VPN-Zugang an "
                       "(fehlt die VPN-Berechtigung urn:lrz.de:vpn?).")
    return h, r


def create_vpn_config(user: str, password: str, *, label: str, tag: str, live_tags: set[str],
                      profile_id: str) -> VpnConfig:
    """Meldet sich mit den LMU-Zugangsdaten im LRZ-eduVPN-Portal an und laedt eine WireGuard-Konfiguration.

    Das LRZ erlaubt nur wenige aktive manuelle Konfigurationen pro Person. Deshalb werden vorher eigene alte
    Konfigurationen derselben Verbindung (``tag``) und solche von nicht mehr existierenden Verbindungen geloescht;
    reicht das nicht, die aelteste andere Bruecken-Konfiguration. Konfigurationen der Person selbst bleiben.
    """
    h, r = _portal_login(user, password)
    for c in portal_configs(r.text):
        t = bridge_tag(c["name"])
        if t is not None and (t == tag or t not in live_tags):
            r = h.post(EDUVPN_PORTAL + "/home", {"action": "delete_config", "connectionId": c["id"]},
                       headers=_PORTAL_HEADERS)
    if 'name="profileId"' not in r.text:
        r = h.get(EDUVPN_PORTAL + "/home")
    if 'name="profileId"' not in r.text:
        others = [c for c in portal_configs(r.text) if bridge_tag(c["name"]) not in (None, tag)]
        if not others:
            raise MwnError("Im LRZ-VPN-Portal ist die Hoechstzahl aktiver Konfigurationen erreicht. Bitte unter "
                           "https://lmu.eduvpn.lrz.de eine nicht mehr benoetigte Konfiguration loeschen.")
        r = h.post(EDUVPN_PORTAL + "/home", {"action": "delete_config", "connectionId": others[-1]["id"]},
                   headers=_PORTAL_HEADERS)
        if 'name="profileId"' not in r.text:
            r = h.get(EDUVPN_PORTAL + "/home")
    if f'value="{profile_id}"' not in r.text:
        raise MwnError(f"VPN-Profil {profile_id} ist fuer dieses Konto nicht verfuegbar.")
    m = re.search(r"(\d{4}-\d{2}-\d{2})\s*ung", r.text) or re.search(r"wird am (\d{4}-\d{2}-\d{2})", r.text)
    if m:
        expires = dt.datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()
    else:
        expires = time.time() + 80 * 86400
    name = f"{BRIDGE_PREFIX} {re.sub(r'[^A-Za-z0-9 ._-]', '', label)[:30].strip() or 'KI'} {tag}"
    r = h.post(EDUVPN_PORTAL + "/home", {"action": "add_config", "profileId": profile_id, "displayName": name[:64]},
               headers=_PORTAL_HEADERS)
    if r.status != 200 or "[Interface]" not in r.text:
        raise MwnError(f"LRZ-VPN-Portal hat keine Konfiguration geliefert (HTTP {r.status}).")
    return parse_wireguard(r.text, expires)


def delete_portal_configs(user: str, password: str, names: set[str]) -> int:
    """Loescht Konfigurationen mit genau diesen Namen (Wartung/Tests)."""
    h, r = _portal_login(user, password)
    n = 0
    for c in portal_configs(r.text):
        if c["name"] in names:
            h.post(EDUVPN_PORTAL + "/home", {"action": "delete_config", "connectionId": c["id"]}, headers=_PORTAL_HEADERS)
            n += 1
    return n


# --------------------------------------------------------------------------- Tunnel
def _helper(req: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(45)
        try:
            s.connect(HELPER_SOCKET)
        except OSError:
            raise MwnError("VPN-Helfer auf dem Server nicht erreichbar.")
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    try:
        return json.loads(buf or b"{}")
    except ValueError:
        return {"ok": False, "error": "ungueltige Antwort des VPN-Helfers"}


def tunnel_name(grant_id: str) -> str:
    return hashlib.sha256(grant_id.encode()).hexdigest()[:8]


@contextmanager
def tunnel(grant_id: str, cfg: VpnConfig) -> Iterator[str]:
    """Baut den WireGuard-Tunnel des Nutzers auf; liefert die Absender-Adresse, an die man Verbindungen bindet."""
    name = tunnel_name(grant_id)
    res = _helper({"action": "up", "name": name, "private_key": cfg.private_key, "address": cfg.address,
                   "peer_public_key": cfg.peer_public_key, "endpoint": cfg.endpoint, "allowed_ips": cfg.allowed_ips,
                   "preshared_key": cfg.preshared_key})
    if not res.get("ok"):
        raise MwnError(f"VPN-Tunnel konnte nicht aufgebaut werden: {res.get('error', 'unbekannt')}")
    try:
        yield res["source_ip"]
    finally:
        _helper({"action": "down", "name": name})
