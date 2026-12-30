from __future__ import annotations

import datetime as dt
from typing import List

from sqlalchemy.orm import Session

from app.models import Asset, utcnow
from app.store.base import MetricRecord, MetricStore


def check_agent_heartbeats(
    db: Session, store: MetricStore, now: dt.datetime | None = None
) -> List[str]:
    """扫描宿主机 Push Agent 节点心跳，超期未上报自动判定离线并写入 infra.node.up = 0。"""
    current = now or utcnow()
    agents = (
        db.query(Asset)
        .filter(Asset.collector_type == "humon_agent", Asset.category == "infra")
        .all()
    )
    marked_down: List[str] = []
    records: List[MetricRecord] = []

    for asset in agents:
        last_seen = asset.last_seen_at or asset.created_at
        timeout = max(30, int(asset.heartbeat_timeout_seconds or 60))
        if (current - last_seen).total_seconds() > timeout:
            asset.status = "down"
            marked_down.append(asset.asset_key)
            records.append(
                MetricRecord(
                    asset_id=asset.id,
                    metric_name="infra.node.up",
                    value=0.0,
                    unit="",
                    collected_at=current,
                )
            )

    if records:
        store.write_batch(db, records)
        db.commit()
    return marked_down
