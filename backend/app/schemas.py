from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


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


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}(?::\d{2})?$")


class AgentTaskPollRequest(BaseModel):
    agent_key: str = Field(..., min_length=1, max_length=128)
    asset_keys: List[str] = Field(default_factory=list, max_length=200)
    wait_seconds: int = Field(25, ge=1, le=30)
    agent_version: str = Field("", max_length=32)


class AgentTaskResultRequest(BaseModel):
    agent_key: str = Field(..., min_length=1, max_length=128)
    result: Dict[str, Any] = Field(default_factory=dict)


class LogSearchRequest(BaseModel):
    date: str = Field("", max_length=16)
    end_date: str = Field("", max_length=16)
    start_time: str = Field("", max_length=16)
    end_time: str = Field("", max_length=16)
    level: str = Field("all", max_length=16)
    keyword: str = Field("", max_length=200)
    is_regex: bool = False
    case_sensitive: bool = False
    context_lines: int = Field(0, ge=0, le=20)
    limit: int = Field(200, ge=1, le=500)
    max_seconds: int = Field(15, ge=3, le=25)
    order: str = Field("desc", max_length=8)
    start_offset: int = Field(0, ge=0)
    scan_start_offset: int = Field(0, ge=0)
    scan_end_offset: int = Field(0, ge=0)

    @field_validator("order")
    @classmethod
    def _validate_order(cls, v: str) -> str:
        s = (v or "desc").strip().lower()
        if s not in ("desc", "asc"):
            raise ValueError("order must be desc or asc")
        return s

    @field_validator("date", "end_date")
    @classmethod
    def _validate_date(cls, v: str) -> str:
        s = v.strip()
        if not s:
            return ""
        if not _DATE_RE.match(s):
            raise ValueError("date must be YYYY-MM-DD")
        dt.datetime.strptime(s, "%Y-%m-%d")
        return s

    @field_validator("start_time", "end_time")
    @classmethod
    def _validate_time(cls, v: str) -> str:
        s = v.strip()
        if not s:
            return ""
        if not _TIME_RE.match(s):
            raise ValueError("time must be HH:MM or HH:MM:SS")
        fmt = "%H:%M:%S" if len(s) == 8 else "%H:%M"
        dt.datetime.strptime(s, fmt)
        return s

    @field_validator("level")
    @classmethod
    def _validate_level(cls, v: str) -> str:
        s = v.strip().upper()
        if s in ("", "ALL"):
            return "all"
        if s not in ("ERROR", "WARN", "INFO", "DEBUG"):
            raise ValueError("level must be all, ERROR, WARN, INFO, or DEBUG")
        return s

    @model_validator(mode="after")
    def _ensure_criteria(self) -> "LogSearchRequest":
        if not self.date and self.end_date:
            self.date = self.end_date
        if self.date and not self.end_date:
            self.end_date = self.date

        if not self.keyword.strip() and not self.date and self.level == "all":
            raise ValueError("请至少填写关键字、日期或日志级别中的一项检索条件")
        if self.date and self.end_date and self.end_date < self.date:
            raise ValueError("结束日期不能早于开始日期")
        if self.is_regex and self.keyword.strip():
            try:
                re.compile(self.keyword.strip())
            except re.error as exc:
                raise ValueError(f"正则表达式无效: {exc}") from exc
        if self.start_time and self.end_time and self.date == self.end_date:
            s_norm = self.start_time + (":00" if len(self.start_time) == 5 else "")
            e_norm = self.end_time + (":59" if len(self.end_time) == 5 else "")
            if e_norm < s_norm:
                raise ValueError("结束时间不能早于开始时间")
        return self
