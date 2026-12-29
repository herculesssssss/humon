from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class AssetSpec:
    asset_key: str
    env_code: str
    category: str  # infra | db | service
    asset_type: str
    name: str
    target: str
    collector_type: str
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class MetricPoint:
    asset_key: str
    metric_name: str
    value: float
    unit: str
    collected_at: dt.datetime
