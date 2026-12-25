from __future__ import annotations

import httpx
import pytest
import respx

from olx_mcp.client import OlxClient
from olx_mcp.errors import OlxApiError


@pytest.mark.asyncio
@respx.mock
async def test_validation_error_is_surfaced(olx_client: OlxClient) -> None:
    respx.post("https://www.olx.ua/api/partner/adverts").mock(
        return_value=httpx.Response(
            400,
            json={
                "error": {
                    "status": 400,
                    "title": "Invalid request",
                    "detail": "Data validation error occurred",
                    "validation": [
                        {"field": "title", "title": "Too short", "detail": "Title is too short"}
                    ],
                }
            },
        )
    )
    with pytest.raises(OlxApiError, match="title: Title is too short") as exc:
        await olx_client.create_advert({"title": "x"})
    assert exc.value.status_code == 400
    assert "user-access" not in exc.value.for_llm()


@pytest.mark.asyncio
@respx.mock
async def test_rate_limit_response_is_clear(olx_client: OlxClient) -> None:
    respx.get("https://www.olx.ua/api/partner/users/me").mock(
        return_value=httpx.Response(
            429,
            json={"error": {"status": 429, "title": "Too Many Requests", "detail": "Slow down"}},
            headers={"Retry-After": "30"},
        )
    )
    with pytest.raises(OlxApiError, match="rate limit") as exc:
        await olx_client.get_me()
    assert exc.value.retry_after == "30"


@pytest.mark.asyncio
@respx.mock
async def test_cloudfront_block_is_explained(olx_client: OlxClient) -> None:
    respx.get("https://www.olx.ua/api/partner/categories").mock(
        return_value=httpx.Response(
            403,
            text="ERROR The request could not be satisfied. Request blocked.",
            headers={"Content-Type": "text/html"},
        )
    )
    with pytest.raises(OlxApiError, match="4500 requests"):
        await olx_client.list_categories()


@pytest.mark.asyncio
@respx.mock
async def test_get_advert_sends_version_header_and_bearer(olx_client: OlxClient) -> None:
    route = respx.get("https://www.olx.ua/api/partner/adverts/55").mock(
        return_value=httpx.Response(200, json={"data": {"id": 55, "title": "Bike"}})
    )
    result = await olx_client.get_advert(55)
    assert result["data"]["id"] == 55
    headers = route.calls[0].request.headers
    assert headers["Authorization"] == "Bearer user-access"
    assert headers["Version"] == "2.0"
    assert "Content-Type" not in headers


@pytest.mark.asyncio
@respx.mock
async def test_deactivate_sends_is_success(olx_client: OlxClient) -> None:
    route = respx.post("https://www.olx.ua/api/partner/adverts/55/commands").mock(
        return_value=httpx.Response(204)
    )
    result = await olx_client.advert_command(55, "deactivate", is_success=True)
    assert result["ok"] is True
    assert route.calls[0].request.content == b'{"command":"deactivate","is_success":true}'


@pytest.mark.asyncio
@respx.mock
async def test_unauthorized_refreshes_once_and_retries(
    olx_client: OlxClient,
) -> None:
    users = respx.get("https://www.olx.ua/api/partner/users/me").mock(
        side_effect=[
            httpx.Response(401, json={"error": "invalid_token", "error_description": "expired"}),
            httpx.Response(200, json={"id": 9, "name": "Ada"}),
        ]
    )
    token = respx.post("https://www.olx.ua/api/open/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "rotated-access",
                "refresh_token": "rotated-refresh",
                "expires_in": 900,
                "token_type": "bearer",
            },
        )
    )
    profile = await olx_client.get_me()
    assert profile["id"] == 9
    assert token.called
    assert users.call_count == 2
    assert users.calls[1].request.headers["Authorization"] == "Bearer rotated-access"
