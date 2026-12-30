from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
import threading
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.store.base import MetricRecord
from app.store.sqlite_store import query_latest_metrics_snapshot, upsert_latest_metrics

logger = logging.getLogger("humon.vm")

VM_METRIC_NAME = "humon_metric"


def _to_utc_timestamp(ts: dt.datetime) -> float:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc).timestamp()
    return ts.astimezone(dt.timezone.utc).timestamp()


def _escape_promql_string(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _build_promql_selector(asset_id: int, metric_names: Optional[List[str]] = None) -> str:
    parts = [f'asset_id="{int(asset_id)}"']
    if metric_names:
        cleaned = [m for m in metric_names if m]
        if len(cleaned) == 1:
            parts.append(f'metric="{_escape_promql_string(cleaned[0])}"')
        elif len(cleaned) > 1:
            pattern = "^(?:" + "|".join(re.escape(m) for m in cleaned) + ")$"
            parts.append(f'metric=~"{_escape_promql_string(pattern)}"')
    return f"{VM_METRIC_NAME}{{{','.join(parts)}}}"


class VictoriaMetricsStore:
    """VictoriaMetrics 时序存储实现：历史曲线走 VM 高压缩存储，最新值双写 SQLite 快照表。"""

    store_type = "victoriametrics"

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 5.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._closed = False
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
            trust_env=False,
            transport=transport,
        )

    def close(self) -> None:
        with self._lock:
            self._closed = True
            try:
                self._client.close()
            except Exception:
                pass

    def _encode_jsonl(self, records: List[MetricRecord]) -> str:
        """按 (asset_id, metric_name, unit) 聚合为 VictoriaMetrics /api/v1/import JSONL 格式。"""
        grouped: Dict[Tuple[int, str, str], List[Tuple[int, float]]] = defaultdict(list)
        for rec in records:
            val = float(rec.value)
            if not math.isfinite(val):
                continue
            ts_ms = int(round(_to_utc_timestamp(rec.collected_at) * 1000))
            grouped[(rec.asset_id, rec.metric_name, rec.unit or "")].append((ts_ms, val))

        lines: List[str] = []
        for (asset_id, metric_name, unit), pairs in grouped.items():
            pairs.sort(key=lambda item: item[0])
            payload = {
                "metric": {
                    "__name__": VM_METRIC_NAME,
                    "asset_id": str(asset_id),
                    "metric": metric_name,
                    "unit": unit,
                },
                "values": [p[1] for p in pairs],
                "timestamps": [p[0] for p in pairs],
            }
            lines.append(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
        return "\n".join(lines)

    def write_batch(self, db: Session, records: List[MetricRecord]) -> int:
        if not records:
            return 0

        # 1. 先更新 SQLite 最新值快照表并立即提交，确保在发起 VM 网络 I/O 前释放 SQLite 写锁（杜绝 database is locked）
        upsert_latest_metrics(db, records)
        db.commit()

        # 2. 批量导入 VictoriaMetrics（遇瞬时网络抖动重试一次，失败记录警告不阻断主采集循环）
        body = self._encode_jsonl(records)
        if not body:
            return 0
        if self._closed:
            return 0

        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                resp = self._client.post(
                    "/api/v1/import",
                    content=body.encode("utf-8"),
                    headers={"Content-Type": "application/x-ndjson"},
                )
                if 200 <= resp.status_code < 300:
                    return len(records)
                last_err = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            except Exception as exc:
                last_err = exc
            if attempt == 0:
                continue

        logger.warning("[Humon] VictoriaMetrics write_batch failed (%d records): %s", len(records), last_err)
        return 0

    def query_latest_by_assets(
        self, db: Session, asset_ids: List[int]
    ) -> Dict[int, Dict[str, Dict[str, object]]]:
        """直接从 SQLite 最新值快照表读取，规避 VM 默认回溯窗口并保持毫秒级延迟。"""
        return query_latest_metrics_snapshot(db, asset_ids)

    def query_series(
        self,
        db: Session,
        asset_id: int,
        start: dt.datetime,
        end: dt.datetime,
        metric_names: Optional[List[str]] = None,
        max_points: int = 120,
    ) -> Dict[str, List[Dict[str, object]]]:
        """通过 VM /api/v1/query_range 拉取时间窗口曲线，利用 VM 服务端步长直接降采样。"""
        start_ts = _to_utc_timestamp(start)
        end_ts = max(start_ts + 1.0, _to_utc_timestamp(end))
        span = end_ts - start_ts
        step_sec = 15
        if max_points > 0:
            step_sec = max(15, int(math.ceil(span / float(max_points))))

        promql = _build_promql_selector(asset_id, metric_names)
        try:
            resp = self._client.get(
                "/api/v1/query_range",
                params={
                    "query": promql,
                    "start": f"{start_ts:.0f}",
                    "end": f"{end_ts:.0f}",
                    "step": f"{step_sec}s",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("[Humon] VictoriaMetrics query_series failed (asset=%s): %s", asset_id, exc)
            return {}

        if payload.get("status") != "success":
            logger.warning("[Humon] VictoriaMetrics query_range error: %s", payload.get("error"))
            return {}

        results = (payload.get("data") or {}).get("result") or []
        grouped: Dict[str, List[Dict[str, object]]] = defaultdict(list)
        for series in results:
            labels = series.get("metric") or {}
            name = str(labels.get("metric") or "").strip()
            if not name:
                continue
            unit = str(labels.get("unit") or "")
            points: List[Dict[str, object]] = []
            for raw_pair in series.get("values") or []:
                if not isinstance(raw_pair, list) or len(raw_pair) < 2:
                    continue
                try:
                    ts_val = float(raw_pair[0])
                    num = float(raw_pair[1])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(num):
                    continue
                iso_ts = (
                    dt.datetime.fromtimestamp(ts_val, tz=dt.timezone.utc)
                    .replace(tzinfo=None)
                    .isoformat()
                    + "Z"
                )
                points.append({"ts": iso_ts, "value": round(num, 2), "unit": unit})
            if points:
                grouped[name] = points

        return dict(grouped)

    def prune_older_than(self, db: Session, cutoff: dt.datetime) -> int:
        """VictoriaMetrics 通过 -retentionPeriod 原生自动过期清理，无需主动 DELETE。"""
        return 0

    def health_check(self) -> Dict[str, object]:
        try:
            resp = self._client.get("/health", timeout=2.0)
            ok = 200 <= resp.status_code < 300
            return {
                "backend": "victoriametrics",
                "url": self.base_url,
                "ok": ok,
                "status_code": resp.status_code,
            }
        except Exception as exc:
            return {
                "backend": "victoriametrics",
                "url": self.base_url,
                "ok": False,
                "error": str(exc),
            }
