from __future__ import annotations

import asyncio
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from olx_mcp.client import OlxClient
from olx_mcp.config import Settings
from olx_mcp.errors import OlxAuthError
from olx_mcp.models import TokenSet
from olx_mcp.oauth import OAuthClient, build_authorize_url, extract_code_from_callback
from olx_mcp.tokens import TokenStore


def test_build_authorize_url_includes_required_oauth_params(settings: Settings) -> None:
    url, state = build_authorize_url(settings, state="fixed-state")
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.path == "/oauth/authorize/"
    assert query["client_id"] == ["client-id"]
    assert query["response_type"] == ["code"]
    assert query["state"] == ["fixed-state"]
    assert query["redirect_uri"] == ["https://example.com/olx/callback"]
    assert "v2" in query["scope"][0]
    assert state == "fixed-state"


def test_extract_code_from_callback_url_validates_state() -> None:
    code = extract_code_from_callback(
        "https://example.com/olx/callback?code=abc123&state=xyz",
        expected_state="xyz",
    )
    assert code == "abc123"
    with pytest.raises(OlxAuthError, match="state mismatch"):
        extract_code_from_callback(
            "https://example.com/olx/callback?code=abc123&state=wrong",
            expected_state="xyz",
        )


@pytest.mark.asyncio
@respx.mock
async def test_refresh_rotates_and_persists_tokens(
    settings: Settings,
    http_client: httpx.AsyncClient,
) -> None:
    store = TokenStore(settings.token_file)
    store.save_user_tokens(
        TokenSet(
            access_token="old-access",
            refresh_token="old-refresh",
            expires_at=time.time() - 10,
            grant="authorization_code",
        )
    )
    route = respx.post("https://www.olx.ua/api/open/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "expires_in": 900,
                "token_type": "bearer",
                "scope": "v2 read write",
            },
        )
    )
    respx.get("https://www.olx.ua/api/partner/users/me").mock(
        return_value=httpx.Response(200, json={"id": 1, "email": "user@example.com"})
    )

    client = OlxClient(settings, http=http_client, token_store=store)
    profile = await client.get_me()
    assert profile["id"] == 1
    assert route.called
    saved = store.load_user_tokens()
    assert saved is not None
    assert saved.access_token == "new-access"
    assert saved.refresh_token == "new-refresh"
    request = route.calls[0].request
    assert b"old-refresh" in request.content
    assert b"client-secret" in request.content


@pytest.mark.asyncio
@respx.mock
async def test_concurrent_refreshes_share_one_token_request(
    settings: Settings,
    http_client: httpx.AsyncClient,
) -> None:
    store = TokenStore(settings.token_file)
    store.save_user_tokens(
        TokenSet(
            access_token="old-access",
            refresh_token="old-refresh",
            expires_at=time.time() - 5,
            grant="authorization_code",
        )
    )
    calls = {"count": 0}

    def token_handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            200,
            json={
                "access_token": f"access-{calls['count']}",
                "refresh_token": f"refresh-{calls['count']}",
                "expires_in": 900,
                "token_type": "bearer",
            },
        )

    respx.post("https://www.olx.ua/api/open/oauth/token").mock(side_effect=token_handler)
    respx.get("https://www.olx.ua/api/partner/users/me").mock(
        return_value=httpx.Response(200, json={"id": 7})
    )

    client = OlxClient(settings, http=http_client, token_store=store)
    results = await asyncio.gather(client.get_me(), client.get_me(), client.get_me())
    assert [item["id"] for item in results] == [7, 7, 7]
    assert calls["count"] == 1
    saved = store.load_user_tokens()
    assert saved is not None
    assert saved.refresh_token == "refresh-1"


@pytest.mark.asyncio
@respx.mock
async def test_client_credentials_used_for_reference_data_without_user_tokens(
    settings: Settings,
    http_client: httpx.AsyncClient,
) -> None:
    token_route = respx.post("https://www.olx.ua/api/open/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "client-access", "expires_in": 900, "token_type": "bearer"},
        )
    )
    categories = respx.get("https://www.olx.ua/api/partner/categories").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "name": "Electronics"}])
    )
    client = OlxClient(settings, http=http_client, token_store=TokenStore(settings.token_file))
    result = await client.list_categories()
    assert result[0]["name"] == "Electronics"
    assert token_route.called
    assert categories.calls[0].request.headers["Authorization"] == "Bearer client-access"
    assert categories.calls[0].request.headers["Version"] == "2.0"
    assert "Content-Type" not in categories.calls[0].request.headers


@pytest.mark.asyncio
@respx.mock
async def test_oauth_error_does_not_include_tokens_in_exception(
    settings: Settings,
    http_client: httpx.AsyncClient,
) -> None:
    respx.post("https://www.olx.ua/api/open/oauth/token").mock(
        return_value=httpx.Response(
            400,
            json={"error": "invalid_grant", "error_description": "Invalid refresh token"},
        )
    )
    oauth = OAuthClient(settings, http_client)
    with pytest.raises(OlxAuthError, match="Invalid refresh token") as exc:
        await oauth.refresh("super-secret-refresh")
    assert "super-secret-refresh" not in str(exc.value)
    assert "client-secret" not in str(exc.value)
