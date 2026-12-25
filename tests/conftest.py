from __future__ import annotations

import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from olx_mcp.client import OlxClient
from olx_mcp.config import Settings
from olx_mcp.models import TokenSet
from olx_mcp.tokens import TokenStore


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    return tmp_path / "tokens.json"


@pytest.fixture
def settings(token_file: Path) -> Settings:
    return Settings(
        client_id="client-id",
        client_secret="client-secret",
        redirect_uri="https://example.com/olx/callback",
        base_url="https://www.olx.ua",
        token_file=token_file,
        timeout_seconds=5,
    )


@pytest.fixture
def user_tokens() -> TokenSet:
    return TokenSet(
        access_token="user-access",
        refresh_token="user-refresh",
        expires_at=time.time() + 3600,
        grant="authorization_code",
    )


@pytest.fixture
async def http_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@pytest.fixture
async def olx_client(
    settings: Settings,
    user_tokens: TokenSet,
    http_client: httpx.AsyncClient,
) -> AsyncIterator[OlxClient]:
    store = TokenStore(settings.token_file)
    store.save_user_tokens(user_tokens)
    client = OlxClient(settings, http=http_client, token_store=store)
    try:
        yield client
    finally:
        await client.aclose()
