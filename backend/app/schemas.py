"""Request bodies (pydantic v2). User-facing models forbid unknown fields, which is how
precise coordinates (lat/lon) are rejected rather than silently ignored."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Lenient(BaseModel):
    """Used for hardware payloads so older/newer firmware with extra fields keeps working."""
    model_config = ConfigDict(extra="ignore")


class SignupIn(Strict):
    identifier: str = Field(min_length=5, max_length=120, description="email or Bangladeshi mobile number")
    password: str = Field(min_length=8, max_length=128)
    consent: bool = Field(description="must be true: the user accepted the privacy/consent screen")
    geohash: str = Field(min_length=1, max_length=12, description="coarse cell; truncated to 5 characters")
    language: Literal["bn", "en"] = "bn"


class LoginIn(Strict):
    identifier: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=1, max_length=128)


class SettingsIn(Strict):
    generator_lph: float | None = Field(default=None, ge=0, le=500)
    fuel_price: float | None = Field(default=None, ge=0, le=1000)
    language: Literal["bn", "en"] | None = None
    zone_id: int | None = None


class ReportIn(Strict):
    kind: Literal["out", "back"]
    client_id: str = Field(min_length=8, max_length=64, description="random per-browser id (distinct-device rule)")


class LoadIn(Strict):
    name: str = Field(min_length=1, max_length=60)
    power_kw: float = Field(gt=0, le=5000)
    hours: float = Field(gt=0, le=24)
    kind: Literal["machine", "battery"] = "machine"


class PlanIn(Strict):
    zone_id: int | None = None
    date: str | None = Field(default=None, description="YYYY-MM-DD, default tomorrow")
    loads: list[LoadIn] | None = Field(default=None, max_length=30)
    generator_lph: float | None = Field(default=None, ge=0, le=500)
    fuel_price: float | None = Field(default=None, ge=0, le=1000)


class HeartbeatIn(Lenient):
    voltage: float | None = Field(default=None, ge=0, le=500)
    battery_v: float | None = Field(default=None, ge=0, le=30)
    mains_ok: bool = True
    rssi: int | None = None
    fw: str | None = Field(default=None, max_length=24)


class MainsLostIn(Lenient):
    voltage: float | None = Field(default=None, ge=0, le=500)
    battery_v: float | None = Field(default=None, ge=0, le=30)


class NoticeIn(Strict):
    title: str = Field(min_length=1, max_length=200)
    body: str | None = Field(default=None, max_length=1000)
    zone_id: int | None = None
    starts_at: str = Field(description="local time YYYY-MM-DDTHH:MM")
    ends_at: str = Field(description="local time YYYY-MM-DDTHH:MM")


class DeviceIn(Strict):
    name: str = Field(min_length=1, max_length=60)
    geohash: str = Field(min_length=1, max_length=12)


class FlagIn(Strict):
    flagged: bool
