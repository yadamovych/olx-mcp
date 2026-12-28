"""Safe persistence of OLX OAuth tokens."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

from olx_mcp.models import TokenSet

logger = logging.getLogger(__name__)


class TokenStore:
    """JSON token file with 0600 permissions, plus env-var fallback."""

    def __init__(
        self,
        path: Path,
        *,
        fallback_access_token: str | None = None,
        fallback_refresh_token: str | None = None,
    ) -> None:
        self.path = path
        self.fallback_access_token = fallback_access_token
        self.fallback_refresh_token = fallback_refresh_token

    def load_user_tokens(self) -> TokenSet | None:
        file_tokens = self._read_file()
        if file_tokens is not None:
            return file_tokens
        if self.fallback_access_token or self.fallback_refresh_token:
            # Env tokens have unknown expiry.
            # Treat the access token as expired if only a refresh token is present.
            expires_at = 0.0 if not self.fallback_access_token else 10**12
            if not self.fallback_access_token:
                return TokenSet(
                    access_token="",
                    refresh_token=self.fallback_refresh_token,
                    expires_at=0.0,
                    grant="authorization_code",
                )
            return TokenSet(
                access_token=self.fallback_access_token,
                refresh_token=self.fallback_refresh_token,
                expires_at=expires_at,
                grant="authorization_code",
            )
        return None

    def save_user_tokens(self, tokens: TokenSet) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = tokens.model_dump()
        fd, tmp_name = tempfile.mkstemp(prefix=".olx-tokens-", dir=self.path.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.path)
            os.chmod(self.path, 0o600)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
        logger.info("Saved OLX user tokens to %s", self.path)

    def _read_file(self) -> TokenSet | None:
        if not self.path.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return TokenSet.model_validate(raw)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning(
                "Could not read OLX token file %s: %s", self.path, exc.__class__.__name__
            )
            return None
