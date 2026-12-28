"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

DEFAULT_BASE_URL = "https://www.olx.ua"
DEFAULT_SCOPE = "v2 read write"
DEFAULT_TOKEN_FILE = Path.home() / ".config" / "olx-mcp" / "tokens.json"
API_VERSION = "2.0"


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


class Settings(BaseModel):
    """OLX MCP settings. Secrets are never logged by this package."""

    client_id: str | None = None
    client_secret: str | None = None
    redirect_uri: str | None = None
    base_url: str = DEFAULT_BASE_URL
    token_file: Path = Field(default=DEFAULT_TOKEN_FILE)
    access_token: str | None = None
    refresh_token: str | None = None
    accept_language: str | None = None
    scope: str = DEFAULT_SCOPE
    timeout_seconds: float = 30.0
    mcp_transport: str = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8000

    @field_validator("base_url")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def partner_api_base(self) -> str:
        return f"{self.base_url}/api/partner"

    @property
    def token_url(self) -> str:
        return f"{self.base_url}/api/open/oauth/token"

    @property
    def authorize_url(self) -> str:
        return f"{self.base_url}/oauth/authorize/"

    @classmethod
    def from_env(cls) -> Settings:
        token_file = _env("OLX_TOKEN_FILE")
        timeout = _env("OLX_TIMEOUT_SECONDS", "30")
        port = _env("OLX_MCP_PORT", "8000")
        return cls(
            client_id=_env("OLX_CLIENT_ID"),
            client_secret=_env("OLX_CLIENT_SECRET"),
            redirect_uri=_env("OLX_REDIRECT_URI"),
            base_url=_env("OLX_BASE_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL,
            token_file=Path(token_file).expanduser() if token_file else DEFAULT_TOKEN_FILE,
            access_token=_env("OLX_ACCESS_TOKEN"),
            refresh_token=_env("OLX_REFRESH_TOKEN"),
            accept_language=_env("OLX_ACCEPT_LANGUAGE"),
            scope=_env("OLX_SCOPE", DEFAULT_SCOPE) or DEFAULT_SCOPE,
            timeout_seconds=float(timeout or 30),
            mcp_transport=_env("OLX_MCP_TRANSPORT", "stdio") or "stdio",
            mcp_host=_env("OLX_MCP_HOST", "127.0.0.1") or "127.0.0.1",
            mcp_port=int(port or 8000),
        )

    def require_client_credentials(self) -> tuple[str, str]:
        if not self.client_id or not self.client_secret:
            raise ValueError(
                "OLX_CLIENT_ID and OLX_CLIENT_SECRET are required. "
                "Register an app at https://developer.olx.ua/ and export both values."
            )
        return self.client_id, self.client_secret
