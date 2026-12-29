from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import MetricSample
from app.store.base import MetricRecord


class SQLiteMetricStore:
    """基于 SQLite (SQLAlchemy) 的轻量时序指标实现。"""

    def write_batch(self, db: Session, records: List[MetricRecord]) -> int:
        if not records:
            return 0
        objs = [
            MetricSample(
                asset_id=r.asset_id,
                metric_name=r.metric_name,
                value=float(r.value),
                unit=r.unit,
                collected_at=r.collected_at,
            )
            for r in records
        ]
        db.add_all(objs)
        db.flush()
        return len(objs)

    def query_latest_by_assets(
        self, db: Session, asset_ids: List[int]
    ) -> Dict[int, Dict[str, Dict[str, object]]]:
        """批量查询指定资产每个指标的最新一条采样值。"""
        if not asset_ids:
            return {}

        subq = (
            db.query(
                MetricSample.asset_id.label("asset_id"),
                MetricSample.metric_name.label("metric_name"),
                func.max(MetricSample.id).label("max_id"),
            )
            .filter(MetricSample.asset_id.in_(asset_ids))
            .group_by(MetricSample.asset_id, MetricSample.metric_name)
            .subquery()
        )
        rows = (
            db.query(MetricSample)
            .join(subq, MetricSample.id == subq.c.max_id)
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

    def prune_older_than(self, db: Session, cutoff: dt.datetime) -> int:
        deleted = (
            db.query(MetricSample)
            .filter(MetricSample.collected_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.commit()
        return int(deleted or 0)
