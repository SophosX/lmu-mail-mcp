"""OAuth-2.1-Autorisierungsserver (fuer claude.ai, ChatGPT & Co.) plus API-Schluessel.

Ablauf: Client registriert sich (DCR) -> /authorize leitet auf unsere Anmeldeseite /connect ->
Person meldet sich mit ihrem LMU-Konto an und waehlt Berechtigungen -> wir pruefen die
Zugangsdaten live beim LRZ, legen eine Verbindung (grant) an und geben einen Code aus ->
Client tauscht Code gegen Access-/Refresh-Token.
"""

from __future__ import annotations

import json
import time

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from . import crypto
from .config import ALL_SCOPES, Config
from .store import Store

MAX_CLIENTS = 2000


def redirect_uri_allowed(uri: str) -> bool:
    """https ueberall; http nur fuer localhost (Desktop-Clients, Claude Code); eigene App-Schemata
    (z. B. cursor://) ja; gefaehrliche Schemata nein."""
    low = uri.lower()
    if low.startswith("https://"):
        return True
    if low.startswith(("http://localhost", "http://127.0.0.1", "http://[::1]")):
        return True
    scheme = low.split(":", 1)[0]
    return "://" in low and scheme not in ("http", "javascript", "data", "file", "vbscript", "about", "blob")


class LmuAuthCode(AuthorizationCode):
    grant_id: str


class LmuRefreshToken(RefreshToken):
    grant_id: str


class LmuAccessToken(AccessToken):
    grant_id: str
    kind: str  # "access" | "apikey"
    email: str


class LmuOAuthProvider:
    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store

    # -- Clients ------------------------------------------------------------
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        raw = self.store.get_client(client_id)
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if self.store.count_clients() >= MAX_CLIENTS:
            raise RegistrationError("invalid_client_metadata", "Registrierungslimit erreicht, bitte spaeter erneut.")
        for uri in client_info.redirect_uris or []:
            if not redirect_uri_allowed(str(uri)):
                raise RegistrationError("invalid_redirect_uri", f"Redirect-URI nicht erlaubt: {uri}")
        self.store.save_client(client_info.client_id, client_info.model_dump_json())

    # -- Autorisierung --------------------------------------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") not in (self.cfg.mcp_url, self.cfg.public_url.rstrip("/")):
            raise AuthorizeError("invalid_target", "Unbekannte Ressource")
        pid = crypto.new_token()
        self.store.save_pending(pid, client.client_id, params.model_dump_json())
        return f"{self.cfg.public_url.rstrip('/')}/connect?req={pid}"

    def issue_code(self, *, pending_params_json: str, client_id: str, grant_id: str, data_key: bytes,
                   scopes: list[str]) -> tuple[str, AuthorizationParams]:
        params = AuthorizationParams.model_validate_json(pending_params_json)
        code = crypto.new_token()
        meta = {
            "client_id": client_id,
            "scopes": scopes,
            "code_challenge": params.code_challenge,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
            "resource": params.resource,
        }
        self.store.add_token(code, grant_id, "code", data_key, time.time() + 300, meta)
        return code, params

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str
                                      ) -> LmuAuthCode | None:
        row = self.store.lookup_token(authorization_code, ("code",))
        if not row:
            return None
        meta = json.loads(row["meta"])
        if meta["client_id"] != client.client_id:
            return None
        return LmuAuthCode(
            code=authorization_code, scopes=meta["scopes"], expires_at=row["expires"], client_id=client.client_id,
            code_challenge=meta["code_challenge"], redirect_uri=meta["redirect_uri"],
            redirect_uri_provided_explicitly=meta["redirect_uri_provided_explicitly"], resource=meta.get("resource"),
            grant_id=row["grant_id"],
        )

    def _issue_tokens(self, grant_id: str, data_key: bytes, scopes: list[str]) -> OAuthToken:
        access = crypto.new_token("lma_")
        refresh = crypto.new_token("lmr_")
        lim = self.cfg.limits
        self.store.add_token(access, grant_id, "access", data_key, time.time() + lim.access_token_ttl_s,
                             {"scopes": scopes})
        self.store.add_token(refresh, grant_id, "refresh", data_key, time.time() + lim.refresh_token_ttl_days * 86400,
                             {"scopes": scopes})
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=lim.access_token_ttl_s,
                          refresh_token=refresh, scope=" ".join(scopes))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: LmuAuthCode
                                          ) -> OAuthToken:
        try:
            data_key, _ = self.store.unlock_password(authorization_code.code, "code", authorization_code.grant_id)
        except Exception:
            raise TokenError("invalid_grant", "Code ungueltig")
        self.store.delete_token(authorization_code.code)  # Einmalverwendung
        self.store.audit(email=self._email(authorization_code.grant_id), grant_id=authorization_code.grant_id,
                         client=client.client_name or client.client_id, action="oauth_token_issued")
        return self._issue_tokens(authorization_code.grant_id, data_key, authorization_code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str
                                 ) -> LmuRefreshToken | None:
        row = self.store.lookup_token(refresh_token, ("refresh",))
        if not row:
            return None
        g = self.store.get_grant(row["grant_id"])
        if not g or g.client_id != client.client_id or self.store.is_blocked(g.email):
            return None
        return LmuRefreshToken(token=refresh_token, client_id=client.client_id, scopes=g.scopes,
                               expires_at=int(row["expires"]) if row["expires"] else None, grant_id=g.id,
                               resource=self.cfg.mcp_url, subject=g.email)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: LmuRefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        try:
            data_key, _ = self.store.unlock_password(refresh_token.token, "refresh", refresh_token.grant_id)
        except Exception:
            raise TokenError("invalid_grant", "Refresh-Token ungueltig")
        granted = refresh_token.scopes
        if scopes and not set(scopes) <= set(granted):
            raise TokenError("invalid_scope", "Mehr Rechte als urspruenglich erteilt")
        self.store.delete_token(refresh_token.token)  # Rotation
        return self._issue_tokens(refresh_token.grant_id, data_key, scopes or granted)

    # -- Ressourcenserver -------------------------------------------------------
    async def load_access_token(self, token: str) -> LmuAccessToken | None:
        row = self.store.lookup_token(token, ("access", "apikey"))
        if not row:
            return None
        g = self.store.get_grant(row["grant_id"])
        if not g or self.store.is_blocked(g.email):
            return None
        meta = json.loads(row["meta"] or "{}")
        scopes = [s for s in meta.get("scopes", g.scopes) if s in g.scopes and s in ALL_SCOPES]
        return LmuAccessToken(
            token=token, client_id=g.client_id or f"apikey:{g.id}", scopes=scopes,
            expires_at=int(row["expires"]) if row["expires"] else None, resource=self.cfg.mcp_url,
            subject=g.email, grant_id=g.id, kind=row["kind"], email=g.email,
        )

    async def revoke_token(self, token: LmuAccessToken | LmuRefreshToken) -> None:
        gid = getattr(token, "grant_id", None)
        if gid:
            self.store.audit(email=self._email(gid), grant_id=gid, client=token.client_id, action="oauth_revoked")
            self.store.delete_grant(gid)

    async def exchange_identity_assertion(self, client, params):  # pragma: no cover
        raise TokenError("unsupported_grant_type", "nicht unterstuetzt")

    def _email(self, grant_id: str) -> str | None:
        g = self.store.get_grant(grant_id)
        return g.email if g else None
