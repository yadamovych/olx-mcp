"""Async OLX Partner API v2 client."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal

import httpx

from olx_mcp.config import API_VERSION, Settings
from olx_mcp.errors import OlxApiError, OlxAuthError, OlxConfigError, parse_error_payload
from olx_mcp.models import TokenSet
from olx_mcp.oauth import OAuthClient, _decode_body
from olx_mcp.tokens import TokenStore

logger = logging.getLogger(__name__)

AuthContext = Literal["user", "client", "auto"]

REFERENCE_PREFIXES = (
    "/categories",
    "/regions",
    "/cities",
    "/districts",
    "/locations",
    "/languages",
    "/currencies",
)


class OlxClient:
    """Partner API client with automatic token refresh and rotation persistence."""

    def __init__(
        self,
        settings: Settings,
        *,
        http: httpx.AsyncClient | None = None,
        token_store: TokenStore | None = None,
    ) -> None:
        self.settings = settings
        self._owns_http = http is None
        self.http = http or httpx.AsyncClient(timeout=settings.timeout_seconds)
        self.token_store = token_store or TokenStore(
            settings.token_file,
            fallback_access_token=settings.access_token,
            fallback_refresh_token=settings.refresh_token,
        )
        self.oauth = OAuthClient(settings, self.http)
        self._user_tokens: TokenSet | None = self.token_store.load_user_tokens()
        self._client_tokens: TokenSet | None = None
        self._refresh_lock = asyncio.Lock()
        self._client_lock = asyncio.Lock()

    @classmethod
    def from_env(cls) -> OlxClient:
        return cls(Settings.from_env())

    async def aclose(self) -> None:
        if self._owns_http:
            await self.http.aclose()

    async def __aenter__(self) -> OlxClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # --- Adverts ---

    async def list_adverts(
        self,
        *,
        offset: int | None = None,
        limit: int | None = None,
        category_ids: str | None = None,
        external_id: str | None = None,
    ) -> Any:
        return await self.request(
            "GET",
            "/adverts",
            params=_clean_params(
                offset=offset,
                limit=limit,
                category_ids=category_ids,
                external_id=external_id,
            ),
            auth="user",
        )

    async def get_advert(self, advert_id: int) -> Any:
        return await self.request("GET", f"/adverts/{advert_id}", auth="user")

    async def get_advert_statistics(self, advert_id: int) -> Any:
        return await self.request("GET", f"/adverts/{advert_id}/statistics", auth="user")

    async def create_advert(self, payload: dict[str, Any]) -> Any:
        return await self.request("POST", "/adverts", json=payload, auth="user")

    async def update_advert(self, advert_id: int, payload: dict[str, Any]) -> Any:
        return await self.request("PUT", f"/adverts/{advert_id}", json=payload, auth="user")

    async def advert_command(
        self,
        advert_id: int,
        command: str,
        *,
        is_success: bool | None = None,
    ) -> Any:
        body: dict[str, Any] = {"command": command}
        if is_success is not None:
            body["is_success"] = is_success
        return await self.request("POST", f"/adverts/{advert_id}/commands", json=body, auth="user")

    async def delete_advert(self, advert_id: int) -> Any:
        return await self.request("DELETE", f"/adverts/{advert_id}", auth="user")

    # --- Categories ---

    async def list_categories(self, parent_id: int | None = None) -> Any:
        return await self.request(
            "GET",
            "/categories",
            params=_clean_params(parent_id=parent_id),
            auth="auto",
        )

    async def get_category(self, category_id: int) -> Any:
        return await self.request("GET", f"/categories/{category_id}", auth="auto")

    async def suggest_categories(self, query: str) -> Any:
        return await self.request("GET", "/categories/suggestion", params={"q": query}, auth="auto")

    async def get_category_attributes(self, category_id: int) -> Any:
        return await self.request("GET", f"/categories/{category_id}/attributes", auth="auto")

    # --- Locations & reference ---

    async def list_regions(self) -> Any:
        return await self.request("GET", "/regions", auth="auto")

    async def get_region(self, region_id: int) -> Any:
        return await self.request("GET", f"/regions/{region_id}", auth="auto")

    async def list_cities(self, *, offset: int | None = None, limit: int | None = None) -> Any:
        return await self.request(
            "GET",
            "/cities",
            params=_clean_params(offset=offset, limit=limit),
            auth="auto",
        )

    async def get_city(self, city_id: int) -> Any:
        return await self.request("GET", f"/cities/{city_id}", auth="auto")

    async def list_city_districts(self, city_id: int) -> Any:
        return await self.request("GET", f"/cities/{city_id}/districts", auth="auto")

    async def list_districts(self) -> Any:
        return await self.request("GET", "/districts", auth="auto")

    async def get_district(self, district_id: int) -> Any:
        return await self.request("GET", f"/districts/{district_id}", auth="auto")

    async def lookup_location(self, latitude: float, longitude: float) -> Any:
        return await self.request(
            "GET",
            "/locations",
            params={"latitude": latitude, "longitude": longitude},
            auth="auto",
        )

    async def list_currencies(self) -> Any:
        return await self.request("GET", "/currencies", auth="auto")

    async def list_languages(self) -> Any:
        return await self.request("GET", "/languages", auth="auto")

    # --- Threads ---

    async def list_threads(
        self,
        *,
        advert_id: int | None = None,
        interlocutor_id: int | None = None,
        offset: int | None = None,
        limit: int | None = None,
    ) -> Any:
        return await self.request(
            "GET",
            "/threads",
            params=_clean_params(
                advert_id=advert_id,
                interlocutor_id=interlocutor_id,
                offset=offset,
                limit=limit,
            ),
            auth="user",
        )

    async def get_thread(self, thread_id: str) -> Any:
        return await self.request("GET", f"/threads/{thread_id}", auth="user")

    async def list_messages(self, thread_id: str) -> Any:
        return await self.request("GET", f"/threads/{thread_id}/messages", auth="user")

    async def send_message(
        self,
        thread_id: str,
        text: str,
        *,
        attachments: list[dict[str, str]] | None = None,
        phone: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {"text": text}
        if attachments:
            body["attachments"] = attachments
        if phone:
            body["phone"] = phone
        return await self.request("POST", f"/threads/{thread_id}/messages", json=body, auth="user")

    async def mark_thread_read(self, thread_id: str) -> Any:
        return await self.request(
            "POST",
            f"/threads/{thread_id}/commands",
            json={"command": "mark-as-read"},
            auth="user",
        )

    # --- Account ---

    async def get_me(self) -> Any:
        return await self.request("GET", "/users/me", auth="user")

    async def get_business_me(self) -> Any:
        return await self.request("GET", "/users-business/me", auth="user")

    async def list_packets(
        self,
        *,
        category_id: int,
        payment_method: str,
        packet_type: str | None = None,
        with_features: int | None = None,
        zone_id: str | None = None,
    ) -> Any:
        return await self.request(
            "GET",
            "/packets",
            params=_clean_params(
                category_id=category_id,
                payment_method=payment_method,
                type=packet_type,
                with_features=with_features,
                zone_id=zone_id,
            ),
            auth="user",
        )

    async def list_paid_features(self) -> Any:
        return await self.request("GET", "/paid-features", auth="user")

    async def get_advert_paid_features(self, advert_id: int) -> Any:
        return await self.request("GET", f"/adverts/{advert_id}/paid-features", auth="user")

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        auth: AuthContext = "auto",
        retry_on_unauthorized: bool = True,
    ) -> Any:
        token = await self._resolve_token(path, auth)
        headers = self._headers(method, token)
        url = f"{self.settings.partner_api_base}{path}"
        try:
            response = await self.http.request(
                method,
                url,
                params=params,
                json=json,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise OlxApiError(f"OLX API request failed: {exc.__class__.__name__}") from exc

        if response.status_code == 401 and retry_on_unauthorized:
            logger.info("OLX API returned 401; refreshing access token and retrying once")
            await self._force_refresh(path, auth)
            return await self.request(
                method,
                path,
                params=params,
                json=json,
                auth=auth,
                retry_on_unauthorized=False,
            )

        if response.status_code == 204:
            return {"ok": True, "status_code": 204}

        payload = _decode_body(response)
        if response.is_error:
            error = parse_error_payload(
                response.status_code,
                payload,
                retry_after=response.headers.get("Retry-After"),
            )
            logger.warning("OLX API %s %s failed with HTTP %s", method, path, response.status_code)
            raise error
        return payload

    def _headers(self, method: str, token: str) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Version": API_VERSION,
            "Accept": "application/json",
        }
        if self.settings.accept_language:
            headers["Accept-Language"] = self.settings.accept_language
        # OLX rejects GET requests that send Content-Type: application/json.
        if method.upper() in {"POST", "PUT", "PATCH"}:
            headers["Content-Type"] = "application/json"
        return headers

    async def _resolve_token(self, path: str, auth: AuthContext) -> str:
        context = auth
        if context == "auto":
            context = "user" if self._has_user_credentials() else "client"
            if context == "client" and not _is_reference_path(path):
                context = "user"
        if context == "user":
            tokens = await self._ensure_user_token()
            return tokens.access_token
        tokens = await self._ensure_client_token()
        return tokens.access_token

    async def _force_refresh(self, path: str, auth: AuthContext) -> None:
        context = auth
        if context == "auto":
            context = "user" if self._has_user_credentials() else "client"
            if context == "client" and not _is_reference_path(path):
                context = "user"
        if context == "user":
            await self._ensure_user_token(force_refresh=True)
            return
        await self._ensure_client_token(force_refresh=True)

    def _has_user_credentials(self) -> bool:
        tokens = self._user_tokens
        return bool(tokens and (tokens.access_token or tokens.refresh_token))

    async def _ensure_user_token(self, *, force_refresh: bool = False) -> TokenSet:
        tokens = self._user_tokens or self.token_store.load_user_tokens()
        self._user_tokens = tokens
        if not force_refresh and tokens and tokens.access_token and not tokens.is_expired():
            return tokens
        async with self._refresh_lock:
            tokens = self.token_store.load_user_tokens() or self._user_tokens
            self._user_tokens = tokens
            if not force_refresh and tokens and tokens.access_token and not tokens.is_expired():
                return tokens
            if not tokens or not tokens.refresh_token:
                raise OlxConfigError(
                    "User authorization is required. Run `olx-mcp auth` to complete the "
                    "authorization_code flow, or set OLX_REFRESH_TOKEN."
                )
            try:
                refreshed = await self.oauth.refresh(tokens.refresh_token)
            except (OlxAuthError, ValueError) as exc:
                raise OlxAuthError(
                    f"{exc} Re-run `olx-mcp auth` if the refresh token expired or was rotated away."
                ) from exc
            refreshed.grant = "authorization_code"
            self.token_store.save_user_tokens(refreshed)
            self._user_tokens = refreshed
            return refreshed

    async def _ensure_client_token(self, *, force_refresh: bool = False) -> TokenSet:
        tokens = self._client_tokens
        if not force_refresh and tokens and not tokens.is_expired():
            return tokens
        async with self._client_lock:
            if not force_refresh and self._client_tokens and not self._client_tokens.is_expired():
                return self._client_tokens
            try:
                self.settings.require_client_credentials()
            except ValueError as exc:
                raise OlxConfigError(str(exc)) from exc
            self._client_tokens = await self.oauth.client_credentials()
            return self._client_tokens


def _clean_params(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _is_reference_path(path: str) -> bool:
    return path.startswith(REFERENCE_PREFIXES)
