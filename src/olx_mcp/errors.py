"""OLX API and configuration errors, formatted for LLM consumption."""

from __future__ import annotations

import json
from typing import Any


class OlxError(Exception):
    """Base error for the OLX MCP package."""


class OlxConfigError(OlxError):
    """Missing or invalid local configuration."""


class OlxAuthError(OlxError):
    """OAuth token acquisition or refresh failed."""


class OlxApiError(OlxError):
    """Partner API request failed."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any = None,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload
        self.retry_after = retry_after

    def for_llm(self) -> str:
        parts = [str(self)]
        if self.status_code is not None:
            parts.append(f"HTTP {self.status_code}")
        if self.retry_after:
            parts.append(f"Retry-After: {self.retry_after}")
        if self.payload is not None:
            parts.append(_safe_payload(self.payload))
        return " | ".join(parts)


def _safe_payload(payload: Any) -> str:
    try:
        return json.dumps(payload, ensure_ascii=False, default=str)
    except TypeError:
        return str(payload)


def parse_error_payload(
    status_code: int,
    body: Any,
    *,
    retry_after: str | None = None,
) -> OlxApiError:
    """Turn an OLX error body into a structured exception."""

    if isinstance(body, str) and ("Request blocked" in body or "could not be satisfied" in body):
        return OlxApiError(
            "OLX blocked this IP after too many requests "
            "(limit is 4500 requests per 5 minutes; the block lasts 30 minutes).",
            status_code=status_code,
            payload={"raw": "cloudfront_block"},
            retry_after=retry_after,
        )

    if status_code == 429:
        return OlxApiError(
            "OLX rate limit exceeded. Wait and retry with a lower request rate.",
            status_code=status_code,
            payload=body if not _looks_secret(body) else None,
            retry_after=retry_after,
        )

    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            title = error.get("title") or "OLX API error"
            detail = error.get("detail") or title
            validation = error.get("validation") or []
            message = f"{title}: {detail}"
            if validation:
                fields = []
                for item in validation:
                    if not isinstance(item, dict):
                        continue
                    field = item.get("field") or "?"
                    item_detail = item.get("detail") or item.get("title") or "invalid"
                    fields.append(f"{field}: {item_detail}")
                if fields:
                    message = f"{message}. Validation: " + "; ".join(fields)
            return OlxApiError(
                message,
                status_code=status_code,
                payload=body,
                retry_after=retry_after,
            )

        if isinstance(error, str):
            description = body.get("error_description") or body.get("error_human_title") or error
            return OlxApiError(
                f"OLX OAuth error ({error}): {description}",
                status_code=status_code,
                payload=body,
                retry_after=retry_after,
            )

        if "message" in body:
            return OlxApiError(
                str(body["message"]),
                status_code=status_code,
                payload=body,
                retry_after=retry_after,
            )

    text = body if isinstance(body, str) else _safe_payload(body)
    snippet = text[:500] if isinstance(text, str) else str(text)[:500]
    return OlxApiError(
        f"OLX API request failed with HTTP {status_code}: {snippet}",
        status_code=status_code,
        payload=body if not isinstance(body, str) else {"raw": snippet},
        retry_after=retry_after,
    )


def _looks_secret(body: Any) -> bool:
    if not isinstance(body, dict):
        return False
    keys = {str(key).lower() for key in body}
    return bool(keys & {"access_token", "refresh_token", "client_secret"})
