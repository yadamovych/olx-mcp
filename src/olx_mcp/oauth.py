"""OAuth 2.0 helpers for OLX Partner API."""

from __future__ import annotations

import logging
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from olx_mcp.config import Settings
from olx_mcp.errors import OlxAuthError, parse_error_payload
from olx_mcp.models import TokenSet

logger = logging.getLogger(__name__)


def build_authorize_url(
    settings: Settings,
    *,
    state: str | None = None,
    redirect_uri: str | None = None,
) -> tuple[str, str]:
    """Return (consent_url, state)."""

    if not settings.client_id:
        raise OlxAuthError("OLX_CLIENT_ID is required to build the consent URL.")
    resolved_state = state or secrets.token_urlsafe(24)
    params: dict[str, str] = {
        "client_id": settings.client_id,
        "response_type": "code",
        "state": resolved_state,
        "scope": settings.scope,
    }
    resolved_redirect = redirect_uri or settings.redirect_uri
    if resolved_redirect:
        params["redirect_uri"] = resolved_redirect
    return f"{settings.authorize_url}?{urlencode(params)}", resolved_state


def extract_code_from_callback(callback: str, *, expected_state: str | None = None) -> str:
    """Accept a raw authorization code or a full callback URL."""

    value = callback.strip()
    if not value:
        raise OlxAuthError("Authorization code is empty.")
    if "://" not in value and "code=" not in value:
        return value

    parsed = urlparse(value)
    query = parse_qs(parsed.query)
    if expected_state is not None:
        returned_state = (query.get("state") or [None])[0]
        if returned_state != expected_state:
            raise OlxAuthError("OAuth state mismatch. Restart `olx-mcp auth` and try again.")
    error = (query.get("error") or [None])[0]
    if error:
        description = (query.get("error_description") or [error])[0]
        raise OlxAuthError(f"OLX authorization failed: {description}")
    code = (query.get("code") or [None])[0]
    if not code:
        raise OlxAuthError("Callback URL did not contain an authorization code.")
    return code


class OAuthClient:
    """HTTP client for `/api/open/oauth/token`."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http

    async def client_credentials(self) -> TokenSet:
        client_id, client_secret = self.settings.require_client_credentials()
        payload = await self._token_request(
            {
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": self.settings.scope,
            }
        )
        return TokenSet.from_oauth_response(payload, grant="client_credentials")

    async def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> TokenSet:
        client_id, client_secret = self.settings.require_client_credentials()
        body: dict[str, str] = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "scope": self.settings.scope,
        }
        resolved_redirect = redirect_uri or self.settings.redirect_uri
        if resolved_redirect:
            body["redirect_uri"] = resolved_redirect
        payload = await self._token_request(body)
        return TokenSet.from_oauth_response(payload, grant="authorization_code")

    async def refresh(self, refresh_token: str) -> TokenSet:
        client_id, client_secret = self.settings.require_client_credentials()
        payload = await self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
            }
        )
        return TokenSet.from_oauth_response(
            payload,
            grant="refresh_token",
            previous_refresh_token=refresh_token,
        )

    async def _token_request(self, body: dict[str, str]) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Version": "2.0",
        }
        try:
            response = await self.http.post(self.settings.token_url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise OlxAuthError(f"OLX token request failed: {exc.__class__.__name__}") from exc

        payload = _decode_body(response)
        if response.is_error:
            error = parse_error_payload(
                response.status_code,
                payload,
                retry_after=response.headers.get("Retry-After"),
            )
            logger.warning("OLX token endpoint returned HTTP %s", response.status_code)
            raise OlxAuthError(error.for_llm())
        if not isinstance(payload, dict) or "access_token" not in payload:
            raise OlxAuthError("OLX token endpoint returned an unexpected response.")
        logger.info("Obtained OLX access token via grant_type=%s", body.get("grant_type"))
        return payload


def _decode_body(response: httpx.Response) -> Any:
    content_type = response.headers.get("Content-Type", "")
    if "json" in content_type or response.content[:1] in (b"{", b"["):
        try:
            return response.json()
        except ValueError:
            return response.text
    return response.text
