from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from mcp import Client

from olx_mcp.client import OlxClient
from olx_mcp.server import create_server


def _tool_payload(result) -> object:
    if result.content:
        text = getattr(result.content[0], "text", None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                pass
    structured = result.structured_content
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]
    return structured


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def mcp_client(olx_client: OlxClient) -> AsyncIterator[Client]:
    server = create_server(olx_client)
    async with Client(server, raise_exceptions=True) as client:
        yield client


@pytest.mark.anyio
@respx.mock
async def test_list_tools_include_core_entities(mcp_client: Client) -> None:
    tools = await mcp_client.list_tools()
    names = {tool.name for tool in tools.tools}
    expected = {
        "list_adverts",
        "get_advert",
        "get_advert_statistics",
        "create_advert",
        "update_advert",
        "activate_advert",
        "deactivate_advert",
        "delete_advert",
        "list_categories",
        "get_category",
        "suggest_categories",
        "get_category_attributes",
        "list_regions",
        "list_cities",
        "list_districts",
        "lookup_location",
        "list_currencies",
        "list_languages",
        "list_threads",
        "get_thread",
        "list_thread_messages",
        "send_thread_message",
        "mark_thread_read",
        "get_current_user",
        "get_business_user",
        "list_packets",
        "list_paid_features",
        "get_advert_paid_features",
    }
    assert expected <= names
    by_name = {tool.name: tool for tool in tools.tools}
    assert by_name["list_adverts"].annotations is not None
    assert by_name["list_adverts"].annotations.read_only_hint is True
    assert by_name["delete_advert"].annotations is not None
    assert by_name["delete_advert"].annotations.destructive_hint is True
    assert by_name["update_advert"].annotations is not None
    assert by_name["update_advert"].annotations.idempotent_hint is True


@pytest.mark.anyio
@respx.mock
async def test_get_current_user_tool(mcp_client: Client) -> None:
    respx.get("https://www.olx.ua/api/partner/users/me").mock(
        return_value=httpx.Response(
            200,
            json={"id": 123, "email": "john@mail.com", "name": "John", "is_business": False},
        )
    )
    result = await mcp_client.call_tool("get_current_user", {})
    assert result.is_error is False
    payload = _tool_payload(result)
    assert payload["id"] == 123
    assert payload["name"] == "John"


@pytest.mark.anyio
@respx.mock
async def test_list_adverts_filters_status_locally(mcp_client: Client) -> None:
    route = respx.get("https://www.olx.ua/api/partner/adverts").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"id": 1, "status": "active", "title": "Active ad title here"},
                    {"id": 2, "status": "limited", "title": "Limited ad title here"},
                ]
            },
        )
    )
    result = await mcp_client.call_tool(
        "list_adverts",
        {"status": "active", "category_id": 10, "limit": 20, "offset": 0},
    )
    assert result.is_error is False
    payload = _tool_payload(result)
    assert [item["id"] for item in payload["data"]] == [1]
    query = dict(route.calls[0].request.url.params)
    assert query["category_ids"] == "10"
    assert query["limit"] == "20"
    assert "status" not in query


@pytest.mark.anyio
@respx.mock
async def test_create_advert_tool_posts_payload(mcp_client: Client) -> None:
    route = respx.post("https://www.olx.ua/api/partner/adverts").mock(
        return_value=httpx.Response(200, json={"data": {"id": 99, "status": "new"}})
    )
    advert = {
        "title": "Nice wooden dining table for sale",
        "description": "Solid oak dining table in good condition, pickup only in Kyiv city centre.",
        "category_id": 123,
        "advertiser_type": "private",
        "contact": {"name": "Yurii", "phone": "380000000000"},
        "location": {"city_id": 1},
        "attributes": [{"code": "state", "value": "used"}],
        "price": {"value": 1500, "currency": "UAH"},
    }
    result = await mcp_client.call_tool("create_advert", {"advert": advert})
    assert result.is_error is False
    payload = _tool_payload(result)
    assert payload["data"]["id"] == 99
    sent = json.loads(route.calls[0].request.content)
    assert sent["title"] == advert["title"]
    assert sent["category_id"] == 123


@pytest.mark.anyio
@respx.mock
async def test_tool_error_includes_olx_validation_details(mcp_client: Client) -> None:
    respx.post("https://www.olx.ua/api/partner/adverts").mock(
        return_value=httpx.Response(
            400,
            json={
                "error": {
                    "status": 400,
                    "title": "Invalid request",
                    "detail": "Data validation error occurred",
                    "validation": [{"field": "description", "detail": "Description is too short"}],
                }
            },
        )
    )
    advert = {
        "title": "Nice wooden dining table for sale",
        "description": "too short",
        "category_id": 123,
        "advertiser_type": "private",
        "contact": {"name": "Yurii"},
        "location": {"city_id": 1},
        "attributes": [],
    }
    result = await mcp_client.call_tool("create_advert", {"advert": advert})
    assert result.is_error is True
    text = result.content[0].text
    assert "description: Description is too short" in text
    assert "user-access" not in text


@pytest.mark.anyio
@respx.mock
async def test_category_and_thread_tools(mcp_client: Client) -> None:
    respx.get("https://www.olx.ua/api/partner/categories/44").mock(
        return_value=httpx.Response(
            200,
            json={"id": 44, "name": "Tables", "is_leaf": True, "photos_limit": 8},
        )
    )
    respx.get("https://www.olx.ua/api/partner/threads").mock(
        return_value=httpx.Response(
            200,
            json=[{"uuid": "550e8400-e29b-41d4-a716-446655440000", "advert_id": 99}],
        )
    )
    category = await mcp_client.call_tool("get_category", {"category_id": 44})
    threads = await mcp_client.call_tool("list_threads", {"advert_id": 99})
    category_payload = _tool_payload(category)
    thread_payload = _tool_payload(threads)
    assert category_payload["photos_limit"] == 8
    assert thread_payload["data"][0]["advert_id"] == 99
