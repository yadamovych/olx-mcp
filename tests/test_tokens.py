from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

from olx_mcp.models import TokenSet
from olx_mcp.tokens import TokenStore


def test_save_user_tokens_sets_owner_only_permissions(token_file: Path) -> None:
    store = TokenStore(token_file)
    tokens = TokenSet(
        access_token="access",
        refresh_token="refresh",
        expires_at=time.time() + 60,
        grant="authorization_code",
    )
    store.save_user_tokens(tokens)

    mode = stat.S_IMODE(token_file.stat().st_mode)
    assert mode == 0o600
    saved = json.loads(token_file.read_text(encoding="utf-8"))
    assert saved["access_token"] == "access"
    assert saved["refresh_token"] == "refresh"


def test_load_falls_back_to_env_tokens(token_file: Path) -> None:
    store = TokenStore(
        token_file,
        fallback_access_token="env-access",
        fallback_refresh_token="env-refresh",
    )
    loaded = store.load_user_tokens()
    assert loaded is not None
    assert loaded.access_token == "env-access"
    assert loaded.refresh_token == "env-refresh"


def test_file_tokens_take_precedence_over_env(token_file: Path) -> None:
    store = TokenStore(
        token_file,
        fallback_access_token="env-access",
        fallback_refresh_token="env-refresh",
    )
    store.save_user_tokens(
        TokenSet(
            access_token="file-access",
            refresh_token="file-refresh",
            expires_at=time.time() + 60,
        )
    )
    loaded = store.load_user_tokens()
    assert loaded is not None
    assert loaded.access_token == "file-access"
    assert os.path.exists(token_file)
