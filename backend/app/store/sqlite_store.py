from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import AssetLatestMetric, MetricSample
from app.store.base import MetricRecord

_UPSERT_CHUNK_SIZE = 150


def upsert_latest_metrics(db: Session, records: List[MetricRecord]) -> int:
    """将本批次指标的最新采样值写入 asset_latest_metrics 快照表（过滤非有限浮点并分片防 SQL 变量超限）。"""
    if not records:
        return 0

    latest_by_key: Dict[Tuple[int, str], MetricRecord] = {}
    for rec in records:
        val = float(rec.value)
        if not math.isfinite(val):
            continue
        key = (rec.asset_id, rec.metric_name)
        prev = latest_by_key.get(key)
        if prev is None or rec.collected_at >= prev.collected_at:
            latest_by_key[key] = rec

    if not latest_by_key:
        return 0

    rows = [
        {
            "asset_id": rec.asset_id,
            "metric_name": rec.metric_name,
            "value": float(rec.value),
            "unit": rec.unit,
            "collected_at": rec.collected_at,
        }
        for rec in latest_by_key.values()
    ]

    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "sqlite"

    if dialect_name == "sqlite":
        for start in range(0, len(rows), _UPSERT_CHUNK_SIZE):
            chunk = rows[start : start + _UPSERT_CHUNK_SIZE]
            stmt = sqlite_insert(AssetLatestMetric).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["asset_id", "metric_name"],
                set_={
                    "value": stmt.excluded.value,
                    "unit": stmt.excluded.unit,
                    "collected_at": stmt.excluded.collected_at,
                },
                where=stmt.excluded.collected_at >= AssetLatestMetric.collected_at,
            )
            db.execute(stmt)
    else:
        for item in rows:
            existing = db.get(AssetLatestMetric, (item["asset_id"], item["metric_name"]))
            if existing is None:
                db.add(AssetLatestMetric(**item))
            elif item["collected_at"] >= existing.collected_at:
                existing.value = item["value"]
                existing.unit = item["unit"]
                existing.collected_at = item["collected_at"]
    db.flush()
    return len(rows)


def query_latest_metrics_snapshot(
    db: Session, asset_ids: List[int]
) -> Dict[int, Dict[str, Dict[str, object]]]:
    """直接从 asset_latest_metrics 快照表按主键范围批量读取最新指标值。"""
    if not asset_ids:
        return {}
    rows = (
        db.query(AssetLatestMetric)
        .filter(AssetLatestMetric.asset_id.in_(asset_ids))
        .all()
    )
    result: Dict[int, Dict[str, Dict[str, object]]] = defaultdict(dict)
    for row in rows:
        result[row.asset_id][row.metric_name] = {
            "value": round(row.value, 2),
            "unit": row.unit,
            "collected_at": row.collected_at.isoformat() + "Z",
        }
    return dict(result)


def backfill_latest_metrics_if_empty(db: Session) -> int:
    """兼容老数据库平滑升级：若快照表为空但 metric_samples 有历史数据，则一次性回填。"""
    if db.query(AssetLatestMetric.asset_id).limit(1).first() is not None:
        return 0
    if db.query(MetricSample.id).limit(1).first() is None:
        return 0

    subq = (
        db.query(
            MetricSample.asset_id.label("asset_id"),
            MetricSample.metric_name.label("metric_name"),
            func.max(MetricSample.id).label("max_id"),
        )
        .group_by(MetricSample.asset_id, MetricSample.metric_name)
        .subquery()
    )
    latest_rows = (
        db.query(MetricSample)
        .join(subq, MetricSample.id == subq.c.max_id)
        .all()
    )
    records = [
        MetricRecord(
            asset_id=row.asset_id,
            metric_name=row.metric_name,
            value=float(row.value),
            unit=row.unit,
            collected_at=row.collected_at,
        )
        for row in latest_rows
    ]
    count = upsert_latest_metrics(db, records)
    db.commit()
    return count


class SQLiteMetricStore:
    """基于 SQLite (SQLAlchemy) 的轻量时序指标实现（配合最新值快照表加速读）。"""

    store_type = "sqlite"

    def write_batch(self, db: Session, records: List[MetricRecord]) -> int:
        if not records:
            return 0
        finite_records = [r for r in records if math.isfinite(float(r.value))]
        if not finite_records:
            return 0
        objs = [
            MetricSample(
                asset_id=r.asset_id,
                metric_name=r.metric_name,
                value=float(r.value),
                unit=r.unit,
                collected_at=r.collected_at,
            )
            for r in finite_records
        ]
        db.add_all(objs)
        upsert_latest_metrics(db, finite_records)
        db.flush()
        return len(objs)

    def query_latest_by_assets(
        self, db: Session, asset_ids: List[int]
    ) -> Dict[int, Dict[str, Dict[str, object]]]:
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
        """查询单资产时间窗口内的多指标历史曲线，超出点数上限时均匀降采样。"""
        q = db.query(MetricSample).filter(
            MetricSample.asset_id == asset_id,
            MetricSample.collected_at >= start,
            MetricSample.collected_at <= end,
        )
        if metric_names:
            q = q.filter(MetricSample.metric_name.in_(metric_names))
        rows = q.order_by(MetricSample.collected_at.asc(), MetricSample.id.asc()).all()

        grouped: Dict[str, List[Dict[str, object]]] = defaultdict(list)
        for row in rows:
            grouped[row.metric_name].append(
                {
                    "ts": row.collected_at.isoformat() + "Z",
                    "value": round(row.value, 2),
                    "unit": row.unit,
                }
            )

        if max_points > 0:
            for name, points in grouped.items():
                if len(points) > max_points:
                    step = len(points) / float(max_points)
                    sampled = [points[int(i * step)] for i in range(max_points - 1)]
                    sampled.append(points[-1])
                    grouped[name] = sampled

        return dict(grouped)

    def prune_older_than(self, db: Session, cutoff: dt.datetime, batch_size: int = 5000) -> int:
        """按批次清理过期历史点，避免大表全量 DELETE 长时间锁库。"""
        total_deleted = 0
        while True:
            id_rows = (
                db.query(MetricSample.id)
                .filter(MetricSample.collected_at < cutoff)
                .limit(batch_size)
                .all()
            )
            if not id_rows:
                break
            ids = [row[0] for row in id_rows]
            deleted = (
                db.query(MetricSample)
                .filter(MetricSample.id.in_(ids))
                .delete(synchronize_session=False)
            )
            db.commit()
            total_deleted += int(deleted or 0)
            if len(ids) < batch_size:
                break
        return total_deleted

    def health_check(self) -> Dict[str, object]:
        return {"backend": "sqlite", "ok": True}

    def close(self) -> None:
        return None
