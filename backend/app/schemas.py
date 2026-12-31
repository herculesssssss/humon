from __future__ import annotations

import datetime as dt
import math
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class EnvironmentOut(BaseModel):
    id: int
    code: str
    name: str
    region: str
    sort_order: int
    asset_count: int = 0


class MetricItemIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    value: float = Field(..., allow_inf_nan=False)
    unit: str = Field("", max_length=32)

    @field_validator("value")
    @classmethod
    def _ensure_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Metric value must be finite")
        return v


def _validate_labels(labels: Dict[str, str]) -> Dict[str, str]:
    if len(labels) > 50:
        raise ValueError("Too many labels (max 50)")
    clean: Dict[str, str] = {}
    for k, v in labels.items():
        ks = str(k).strip()[:64]
        vs = str(v).strip()[:256]
        if ks:
            clean[ks] = vs
    return clean


class IngestPayload(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=128)
    name: Optional[str] = Field(None, max_length=128)
    env: str = Field("prod", min_length=1, max_length=64)
    category: str = Field("infra", pattern="^(infra|db|service)$")
    asset_type: str = Field("host", min_length=1, max_length=32)
    target: str = Field("", max_length=256)
    labels: Dict[str, str] = Field(default_factory=dict)
    agent_version: str = Field("", max_length=32)
    interval_seconds: int = Field(15, ge=5, le=3600)
    collected_at: Optional[dt.datetime] = None
    metrics: List[MetricItemIn] = Field(default_factory=list, max_length=500)

    @field_validator("labels")
    @classmethod
    def _check_labels(cls, v: Dict[str, str]) -> Dict[str, str]:
        return _validate_labels(v)


class IngestResponse(BaseModel):
    status: str = "accepted"
    asset_id: int
    asset_key: str
    accepted_metrics: int


_LOG_TRUNCATE_SUFFIX = " ... [truncated]"
_STACK_TRUNCATE_SUFFIX = "\n... [truncated]"


def _truncate_str(value: Any, max_len: int, suffix: str = "") -> Any:
    if not isinstance(value, str) or len(value) <= max_len:
        return value
    if suffix and max_len > len(suffix):
        return value[: max_len - len(suffix)] + suffix
    return value[:max_len]


class LogEntryIn(BaseModel):
    timestamp: Optional[dt.datetime] = None
    level: str = Field("INFO", max_length=16)
    logger: str = ""
    source: str = ""
    message: str = Field(..., min_length=1)
    stack_trace: str = ""

    @field_validator("logger", "source", mode="before")
    @classmethod
    def _truncate_meta(cls, v: Any) -> Any:
        return _truncate_str(v, 128)

    @field_validator("message", mode="before")
    @classmethod
    def _truncate_message(cls, v: Any) -> Any:
        return _truncate_str(v, 4000, _LOG_TRUNCATE_SUFFIX)

    @field_validator("stack_trace", mode="before")
    @classmethod
    def _truncate_stack(cls, v: Any) -> Any:
        return _truncate_str(v, 16000, _STACK_TRUNCATE_SUFFIX)


class LogIngestPayload(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=128)
    name: Optional[str] = Field(None, max_length=128)
    env: str = Field("prod", min_length=1, max_length=64)
    category: str = Field("service", pattern="^(infra|db|service)$")
    asset_type: str = Field("java", min_length=1, max_length=32)
    target: str = Field("", max_length=256)
    labels: Dict[str, str] = Field(default_factory=dict)
    entries: List[LogEntryIn] = Field(default_factory=list, max_length=500)

    @field_validator("labels")
    @classmethod
    def _check_labels(cls, v: Dict[str, str]) -> Dict[str, str]:
        return _validate_labels(v)


class LogIngestResponse(BaseModel):
    status: str = "accepted"
    asset_id: int
    asset_key: str
    accepted_logs: int
