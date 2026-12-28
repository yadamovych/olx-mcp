"""Pydantic models for OAuth tokens and advert write payloads."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TokenSet(BaseModel):
    """Persisted OAuth tokens. Refresh tokens rotate and must be stored after every refresh."""

    access_token: str
    refresh_token: str | None = None
    expires_at: float
    token_type: str = "bearer"
    scope: str | None = None
    grant: Literal["authorization_code", "client_credentials", "refresh_token"] | None = None

    def is_expired(self, *, skew_seconds: float = 60.0) -> bool:
        return time.time() >= (self.expires_at - skew_seconds)

    @classmethod
    def from_oauth_response(
        cls,
        payload: dict[str, Any],
        *,
        grant: Literal["authorization_code", "client_credentials", "refresh_token"] | None = None,
        previous_refresh_token: str | None = None,
    ) -> TokenSet:
        expires_in = payload.get("expires_in")
        if expires_in is None:
            raise ValueError("OLX token response did not include expires_in")
        refresh_token = payload.get("refresh_token") or previous_refresh_token
        return cls(
            access_token=payload["access_token"],
            refresh_token=refresh_token,
            expires_at=time.time() + float(expires_in),
            token_type=str(payload.get("token_type") or "bearer"),
            scope=payload.get("scope"),
            grant=grant,
        )


class AdvertContact(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str
    phone: str | None = None


class AdvertLocation(BaseModel):
    model_config = ConfigDict(extra="allow")

    city_id: int
    district_id: int | None = None
    latitude: float | None = None
    longitude: float | None = None


class AdvertPrice(BaseModel):
    model_config = ConfigDict(extra="allow")

    value: float | None = None
    currency: str | None = None
    negotiable: bool | None = None
    trade: bool | None = None
    budget: bool | None = None


class AdvertSalary(BaseModel):
    model_config = ConfigDict(extra="allow")

    value_from: float | None = None
    value_to: float | None = None
    currency: str | None = None
    negotiable: bool | None = None
    type: Literal["hourly", "monthly"] | None = None


class AdvertAttribute(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str
    value: str | int | float | None = None
    values: list[Any] | None = None


class AdvertImage(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str


class AdvertWrite(BaseModel):
    """Create/update advert body matching OLX Partner API v2."""

    model_config = ConfigDict(extra="allow")

    title: str = Field(description="Advert title, 16-150 characters.")
    description: str = Field(description="Advert description, 80-9000 characters.")
    category_id: int
    advertiser_type: Literal["private", "business"]
    contact: AdvertContact
    location: AdvertLocation
    attributes: list[AdvertAttribute] = Field(
        description=(
            "Category attributes from get_category_attributes. Required attributes must be present."
        )
    )
    external_id: str | None = None
    external_url: str | None = None
    images: list[AdvertImage] | None = None
    price: AdvertPrice | None = Field(
        default=None,
        description="Used by most goods categories. Required by many of those categories.",
    )
    salary: AdvertSalary | None = Field(
        default=None,
        description="Used by jobs categories. Currency must be uppercase, e.g. UAH.",
    )
    courier: bool | None = None
    auto_extend_enabled: bool | None = None
    product_safety_regulation: dict[str, Any] | None = None

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)
