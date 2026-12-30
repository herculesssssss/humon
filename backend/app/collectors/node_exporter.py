from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.models import Asset, utcnow
from app.services.wecom import sanitize_url_secrets
from app.store.base import MetricRecord, MetricStore

logger = logging.getLogger("humon.node_exporter")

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
    "devfs",
    "tracefs",
    "debugfs",
    "pstore",
    "mqueue",
    "hugetlbfs",
    "fusectl",
    "securityfs",
    "configfs",
    "rpc_pipefs",
    "nsfs",
    "efivarfs",
    "iso9660",
    "udf",
    "binfmt_misc",
}
_IGNORED_MOUNT_PREFIXES = (
    "/proc",
    "/sys",
    "/dev",
    "/run",
    "/boot",
    "/snap",
    "/var/lib/docker",
    "/var/lib/containerd",
    "/var/lib/kubelet",
    "/System/Volumes",
)


def _is_ignored_mount(mountpoint: str, fstype: str) -> bool:
    if not mountpoint or fstype.lower() in _IGNORED_FS_TYPES:
        return True
    if mountpoint == "/":
        return False
    for prefix in _IGNORED_MOUNT_PREFIXES:
        if mountpoint == prefix or mountpoint.startswith(prefix + "/"):
            return True
    return False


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
    disk_io_time_s: Dict[str, float]
    disk_iops_total: float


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
        if not math.isfinite(value):  # 过滤 NaN / +Inf / -Inf，避免污染 JSON 序列化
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
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    def evict_asset(self, asset_key: str) -> None:
        self._prev.pop(asset_key, None)
        self._diagnostics.pop(asset_key, None)

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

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
        fs_files: Dict[str, float] = {}
        fs_files_free: Dict[str, float] = {}
        fs_device: Dict[str, str] = {}
        disk_io_time_s: Dict[str, float] = {}
        disk_iops_total = 0.0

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
            elif s.name in (
                "node_filesystem_size_bytes",
                "node_filesystem_avail_bytes",
                "node_filesystem_files",
                "node_filesystem_files_free",
            ):
                fstype = s.labels.get("fstype", "")
                mount = s.labels.get("mountpoint", "")
                if _is_ignored_mount(mount, fstype):
                    continue
                if s.labels.get("device"):
                    fs_device[mount] = s.labels["device"]
                if s.name == "node_filesystem_size_bytes":
                    fs_size[mount] = s.value
                elif s.name == "node_filesystem_avail_bytes":
                    fs_avail[mount] = s.value
                elif s.name == "node_filesystem_files":
                    fs_files[mount] = s.value
                else:
                    fs_files_free[mount] = s.value
            elif s.name in (
                "node_disk_io_time_seconds_total",
                "node_disk_reads_completed_total",
                "node_disk_writes_completed_total",
            ):
                dev = s.labels.get("device", "")
                if not dev or dev.startswith(("loop", "ram", "sr", "fd")):
                    continue
                if s.name == "node_disk_io_time_seconds_total":
                    disk_io_time_s[dev] = s.value
                else:
                    disk_iops_total += s.value

        results: List[Tuple[str, float, str]] = [("infra.node.up", 1.0, "")]

        prev = self._prev.get(asset_key)
        curr = _CounterSnapshot(
            ts=ts,
            cpu_idle=cpu_idle,
            cpu_total=cpu_total,
            net_rx_bytes=net_rx,
            net_tx_bytes=net_tx,
            disk_io_time_s=disk_io_time_s,
            disk_iops_total=disk_iops_total,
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
                if curr.disk_io_time_s and prev.disk_io_time_s:
                    io_utils: List[float] = []
                    for dev, cur_io in curr.disk_io_time_s.items():
                        prev_io = prev.disk_io_time_s.get(dev)
                        if prev_io is not None and cur_io >= prev_io:
                            io_utils.append(min(100.0, ((cur_io - prev_io) / dt_sec) * 100.0))
                    if io_utils:
                        results.append(("infra.disk.io_util_pct", round(max(io_utils), 2), "%"))
                d_iops = curr.disk_iops_total - prev.disk_iops_total
                if curr.disk_iops_total > 0 and prev.disk_iops_total > 0 and d_iops >= 0:
                    results.append(("infra.disk.iops", round(d_iops / dt_sec, 2), "/s"))

        if mem_total > 0:
            mem_pct = max(0.0, min(100.0, (1.0 - mem_avail / mem_total) * 100.0))
            results.append(("infra.mem.usage_pct", round(mem_pct, 2), "%"))

        # 多盘监控：按块设备去重后为每个真实分区上报分盘指标，同时将最高使用率写入 infra.disk.usage_pct
        valid_mounts = [m for m in fs_size if m in fs_avail and fs_size[m] > 0]
        # 优先保留根分区 '/'，其余按路径长短排序以便同一设备 bind mount 去重
        valid_mounts.sort(key=lambda m: (0 if m == "/" else 1, len(m), m))
        seen_devices = set()
        disk_usages: List[float] = []
        inode_usages: List[float] = []
        bytes_per_gb = float(1024 ** 3)
        for mount in valid_mounts:
            dev = fs_device.get(mount, "")
            if dev and dev in seen_devices:
                continue
            if dev:
                seen_devices.add(dev)
            size_bytes = fs_size[mount]
            avail_bytes = max(0.0, min(size_bytes, fs_avail[mount]))
            used_bytes = size_bytes - avail_bytes
            pct = max(0.0, min(100.0, (used_bytes / size_bytes) * 100.0))
            disk_usages.append(pct)
            results.append((f"infra.disk.usage_pct[{mount}]", round(pct, 2), "%"))
            results.append((f"infra.disk.used_gb[{mount}]", round(used_bytes / bytes_per_gb, 2), "GB"))
            results.append((f"infra.disk.total_gb[{mount}]", round(size_bytes / bytes_per_gb, 2), "GB"))
            total_inodes = fs_files.get(mount, 0.0)
            if total_inodes > 0 and mount in fs_files_free:
                free_inodes = max(0.0, min(total_inodes, fs_files_free[mount]))
                inode_pct = max(0.0, min(100.0, (1.0 - free_inodes / total_inodes) * 100.0))
                inode_usages.append(inode_pct)
                results.append((f"infra.disk.inode_pct[{mount}]", round(inode_pct, 2), "%"))

        if disk_usages:
            results.append(("infra.disk.usage_pct", round(max(disk_usages), 2), "%"))
        if inode_usages:
            results.append(("infra.disk.inode_pct", round(max(inode_usages), 2), "%"))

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
        sem = asyncio.Semaphore(16)
        async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
            async def _scrape_one(asset: Asset) -> Tuple[Asset, Optional[str], Optional[str]]:
                async with sem:
                    try:
                        resp = await client.get(asset.target)
                        resp.raise_for_status()
                        return asset, resp.text, None
                    except Exception as exc:
                        safe_err = sanitize_url_secrets(str(exc))[:300]
                        logger.warning("[Humon] node_exporter scrape failed for %s: %s", asset.asset_key, safe_err)
                        return asset, None, safe_err

            outcomes = await asyncio.gather(*(_scrape_one(a) for a in assets))
            for asset, body, err_msg in outcomes:
                if body is not None:
                    extracted = self.extract_metrics(asset.asset_key, body, collected_at=now)
                    asset.last_seen_at = now
                    self._diagnostics[asset.asset_key] = {}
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
                else:
                    asset.status = "down"
                    self._diagnostics[asset.asset_key] = {"last_error": err_msg or "Scrape failed"}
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
