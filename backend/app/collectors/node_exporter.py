from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.models import Asset, utcnow
from app.store.base import MetricRecord, MetricStore

_LINE_RE = re.compile(
    r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^}]*)\})?\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|NaN|\+Inf|-Inf)"
)
_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:\\.|[^"\\])*)"')
_IGNORED_FS_TYPES = {
    "tmpfs",
    "devtmpfs",
    "overlay",
    "squashfs",
    "proc",
    "sysfs",
    "cgroup",
    "cgroup2",
    "autofs",
    "ramfs",
}


@dataclass
class PromSample:
    name: str
    labels: Dict[str, str]
    value: float


@dataclass
class _CounterSnapshot:
    ts: dt.datetime
    cpu_idle: float
    cpu_total: float
    net_rx_bytes: float
    net_tx_bytes: float


def parse_prometheus_text(text: str) -> List[PromSample]:
    """解析标准 Prometheus Exposition Text Format 文本。"""
    samples: List[PromSample] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE_RE.match(line)
        if not match:
            continue
        metric_name, labels_raw, val_str = match.group(1), match.group(2), match.group(3)
        try:
            value = float(val_str)
        except ValueError:
            continue
        if value != value:  # NaN
            continue
        labels: Dict[str, str] = {}
        if labels_raw:
            for k, v in _LABEL_RE.findall(labels_raw):
                labels[k] = v.replace('\\"', '"').replace("\\\\", "\\")
        samples.append(PromSample(name=metric_name, labels=labels, value=value))
    return samples


class NodeExporterCollector:
    """Pull 模式抓取标准 node_exporter (/metrics)，兼容存量主机监控。"""

    def __init__(self, timeout_seconds: float = 5.0) -> None:
        self._timeout = timeout_seconds
        self._prev: Dict[str, _CounterSnapshot] = {}

    def extract_metrics(
        self, asset_key: str, text: str, collected_at: Optional[dt.datetime] = None
    ) -> List[Tuple[str, float, str]]:
        """从 node_exporter 文本提取标准指标，并对 Counter 类指标做相邻差值计算。"""
        ts = collected_at or utcnow()
        samples = parse_prometheus_text(text)

        cpu_idle = 0.0
        cpu_total = 0.0
        mem_total = 0.0
        mem_avail = 0.0
        load_1m: Optional[float] = None
        net_rx = 0.0
        net_tx = 0.0
        fs_size: Dict[str, float] = {}
        fs_avail: Dict[str, float] = {}

        for s in samples:
            if s.name == "node_cpu_seconds_total":
                cpu_total += s.value
                if s.labels.get("mode") == "idle":
                    cpu_idle += s.value
            elif s.name == "node_memory_MemTotal_bytes":
                mem_total = s.value
            elif s.name == "node_memory_MemAvailable_bytes":
                mem_avail = s.value
            elif s.name == "node_load1":
                load_1m = s.value
            elif s.name == "node_network_receive_bytes_total":
                dev = s.labels.get("device", "")
                if dev and dev != "lo" and not dev.startswith(("veth", "docker", "br-")):
                    net_rx += s.value
            elif s.name == "node_network_transmit_bytes_total":
                dev = s.labels.get("device", "")
                if dev and dev != "lo" and not dev.startswith(("veth", "docker", "br-")):
                    net_tx += s.value
            elif s.name in ("node_filesystem_size_bytes", "node_filesystem_avail_bytes"):
                fstype = s.labels.get("fstype", "")
                mount = s.labels.get("mountpoint", "")
                if not mount or fstype in _IGNORED_FS_TYPES:
                    continue
                if s.name == "node_filesystem_size_bytes":
                    fs_size[mount] = s.value
                else:
                    fs_avail[mount] = s.value

        results: List[Tuple[str, float, str]] = [("infra.node.up", 1.0, "")]

        prev = self._prev.get(asset_key)
        curr = _CounterSnapshot(
            ts=ts,
            cpu_idle=cpu_idle,
            cpu_total=cpu_total,
            net_rx_bytes=net_rx,
            net_tx_bytes=net_tx,
        )
        self._prev[asset_key] = curr

        if prev is not None:
            dt_sec = (curr.ts - prev.ts).total_seconds()
            delta_total = curr.cpu_total - prev.cpu_total
            delta_idle = curr.cpu_idle - prev.cpu_idle
            if delta_total > 0 and delta_idle >= 0:
                cpu_pct = max(0.0, min(100.0, (1.0 - delta_idle / delta_total) * 100.0))
                results.append(("infra.cpu.usage_pct", round(cpu_pct, 2), "%"))
            if dt_sec > 0:
                rx_delta = curr.net_rx_bytes - prev.net_rx_bytes
                tx_delta = curr.net_tx_bytes - prev.net_tx_bytes
                if rx_delta >= 0:
                    results.append(
                        ("infra.net.rx_kbps", round((rx_delta * 8.0) / dt_sec / 1000.0, 2), "kbps")
                    )
                if tx_delta >= 0:
                    results.append(
                        ("infra.net.tx_kbps", round((tx_delta * 8.0) / dt_sec / 1000.0, 2), "kbps")
                    )

        if mem_total > 0:
            mem_pct = max(0.0, min(100.0, (1.0 - mem_avail / mem_total) * 100.0))
            results.append(("infra.mem.usage_pct", round(mem_pct, 2), "%"))

        # 优先取根分区 '/'，若无则取最大真实分区
        disk_mount = "/" if "/" in fs_size and "/" in fs_avail else None
        if disk_mount is None and fs_size:
            candidates = [m for m in fs_size if m in fs_avail and fs_size[m] > 0]
            if candidates:
                disk_mount = max(candidates, key=lambda m: fs_size[m])
        if disk_mount and fs_size.get(disk_mount, 0.0) > 0:
            disk_pct = max(
                0.0, min(100.0, (1.0 - fs_avail[disk_mount] / fs_size[disk_mount]) * 100.0)
            )
            results.append(("infra.disk.usage_pct", round(disk_pct, 2), "%"))

        if load_1m is not None:
            results.append(("infra.load.1m", round(load_1m, 2), ""))

        return results

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = (
            db.query(Asset)
            .filter(Asset.collector_type == "node_exporter", Asset.target != "")
            .all()
        )
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for asset in assets:
                try:
                    resp = await client.get(asset.target)
                    resp.raise_for_status()
                    extracted = self.extract_metrics(asset.asset_key, resp.text, collected_at=now)
                    asset.last_seen_at = now
                    vals = {m[0]: m[1] for m in extracted}
                    asset.status = derive_asset_status(asset.category, vals)
                    for name, val, unit in extracted:
                        records.append(
                            MetricRecord(
                                asset_id=asset.id,
                                metric_name=name,
                                value=val,
                                unit=unit,
                                collected_at=now,
                            )
                        )
                except Exception:
                    asset.status = "down"
                    records.append(
                        MetricRecord(
                            asset_id=asset.id,
                            metric_name="infra.node.up",
                            value=0.0,
                            unit="",
                            collected_at=now,
                        )
                    )

        written = store.write_batch(db, records)
        db.commit()
        return written
