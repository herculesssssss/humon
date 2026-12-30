from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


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
    value: float
    unit: str = ""


class IngestPayload(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=128)
    name: Optional[str] = None
    env: str = Field("prod", min_length=1, max_length=64)
    category: str = Field("infra", pattern="^(infra|db|service)$")
    asset_type: str = Field("host", min_length=1, max_length=32)
    target: str = ""
    labels: Dict[str, str] = Field(default_factory=dict)
    agent_version: str = Field("", max_length=32)
    interval_seconds: int = Field(15, ge=5, le=3600)
    collected_at: Optional[dt.datetime] = None
    metrics: List[MetricItemIn] = Field(default_factory=list)


class IngestResponse(BaseModel):
    status: str = "accepted"
    asset_id: int
    asset_key: str
    accepted_metrics: int


class LogEntryIn(BaseModel):
    timestamp: Optional[dt.datetime] = None
    level: str = Field("INFO", max_length=16)
    logger: str = Field("", max_length=128)
    source: str = Field("", max_length=128)
    message: str = Field(..., min_length=1, max_length=8192)
    stack_trace: str = Field("", max_length=32768)


class LogIngestPayload(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=128)
    name: Optional[str] = None
    env: str = Field("prod", min_length=1, max_length=64)
    category: str = Field("service", pattern="^(infra|db|service)$")
    asset_type: str = Field("java", min_length=1, max_length=32)
    target: str = ""
    labels: Dict[str, str] = Field(default_factory=dict)
    entries: List[LogEntryIn] = Field(default_factory=list, max_length=500)


class LogIngestResponse(BaseModel):
    status: str = "accepted"
    asset_id: int
    asset_key: str
    accepted_logs: int
