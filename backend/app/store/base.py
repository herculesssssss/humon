from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol

from sqlalchemy.orm import Session


@dataclass
class MetricRecord:
    asset_id: int
    metric_name: str
    value: float
    unit: str
    collected_at: dt.datetime


class MetricStore(Protocol):
    """指标存储薄抽象接口，便于未来从 SQLite 平滑演进到 VictoriaMetrics / PostgreSQL。"""

    def write_batch(self, db: Session, records: List[MetricRecord]) -> int: ...

    def query_latest_by_assets(
        self, db: Session, asset_ids: List[int]
    ) -> Dict[int, Dict[str, Dict[str, object]]]: ...

    def query_series(
        self,
        db: Session,
        asset_id: int,
        start: dt.datetime,
        end: dt.datetime,
        metric_names: Optional[List[str]] = None,
        max_points: int = 120,
    ) -> Dict[str, List[Dict[str, object]]]: ...

    def prune_older_than(self, db: Session, cutoff: dt.datetime) -> int: ...
