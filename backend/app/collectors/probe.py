from __future__ import annotations

import asyncio
import datetime as dt
import logging
import socket
import ssl
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.collectors.node_exporter import parse_prometheus_text
from app.models import Asset, utcnow
from app.services.wecom import sanitize_url_secrets
from app.store.base import MetricRecord, MetricStore

logger = logging.getLogger("humon.probe")


@dataclass
class ProbeTargetConfig:
    collector_type: str  # http_probe | tcp_probe
    target: str
    method: str = "GET"
    expected_status: int = 200
    timeout_seconds: float = 5.0
    verify_ssl: bool = True
    check_ssl: bool = True
    headers: Dict[str, str] = field(default_factory=dict)


@dataclass
class _ProbeSample:
    ok: bool
    latency_ms: float


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_vals) - 1)))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return sorted_vals[idx]


def fetch_ssl_expiry_days(
    hostname: str, port: int = 443, timeout_seconds: float = 5.0
) -> Tuple[Optional[float], str]:
    """同步握手获取 HTTPS 服务端证书剩余天数与到期日期（放入线程调用）。"""
    ctx = ssl.create_default_context()
    with socket.create_connection((hostname, port), timeout=timeout_seconds) as sock:
        with ctx.wrap_socket(sock, server_hostname=hostname) as tls_sock:
            cert = tls_sock.getpeercert()
    if not cert:
        return None, ""
    not_after = cert.get("notAfter")
    if not not_after:
        return None, ""
    expires_ts = ssl.cert_time_to_seconds(not_after)
    expires_dt = dt.datetime.fromtimestamp(expires_ts, tz=dt.timezone.utc)
    now_dt = dt.datetime.now(dt.timezone.utc)
    days_left = (expires_dt - now_dt).total_seconds() / 86400.0
    return round(days_left, 1), expires_dt.strftime("%Y-%m-%d")


def _parse_probe_configs(yaml_data: Dict[str, Any]) -> Dict[str, ProbeTargetConfig]:
    configs: Dict[str, ProbeTargetConfig] = {}
    assets_cfg = yaml_data.get("assets") if isinstance(yaml_data, dict) else None
    if not isinstance(assets_cfg, list):
        return configs
    for item in assets_cfg:
        if not isinstance(item, dict):
            continue
        ctype = str(item.get("collector_type", "")).strip()
        if ctype not in ("http_probe", "tcp_probe"):
            continue
        asset_key = str(item.get("asset_key", "")).strip()
        target = str(item.get("target") or "").strip()
        if not asset_key or not target:
            continue
        probe_cfg = item.get("probe") if isinstance(item.get("probe"), dict) else {}
        raw_headers = probe_cfg.get("headers")
        headers = (
            {str(k): str(v) for k, v in raw_headers.items()}
            if isinstance(raw_headers, dict)
            else {}
        )
        configs[asset_key] = ProbeTargetConfig(
            collector_type=ctype,
            target=target,
            method=str(probe_cfg.get("method", "GET")).upper(),
            expected_status=int(probe_cfg.get("expected_status", 200)),
            timeout_seconds=float(probe_cfg.get("timeout_seconds", 5.0)),
            verify_ssl=bool(probe_cfg.get("verify_ssl", True)),
            check_ssl=bool(probe_cfg.get("check_ssl", True)),
            headers=headers,
        )
    return configs


class ProbeCollector:
    """Blackbox 风格 HTTP/TCP 主动拨测器，支持滚动 P50/P95 延迟、错误率及 HTTPS SSL 证书到期检测。"""

    def __init__(
        self,
        configs: Optional[Dict[str, ProbeTargetConfig]] = None,
        window_size: int = 20,
    ) -> None:
        self._configs: Dict[str, ProbeTargetConfig] = dict(configs or {})
        self._window_size = max(5, window_size)
        self._history: Dict[str, Deque[_ProbeSample]] = {}
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    @classmethod
    def from_yaml(cls, yaml_data: Dict[str, Any]) -> "ProbeCollector":
        return cls(configs=_parse_probe_configs(yaml_data))

    def reload_from_yaml(self, yaml_data: Dict[str, Any]) -> None:
        self._configs = _parse_probe_configs(yaml_data)

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

    def _record_window_metrics(
        self, asset_key: str, ok: bool, latency_ms: float
    ) -> List[Tuple[str, float, str]]:
        hist = self._history.get(asset_key)
        if hist is None:
            hist = deque(maxlen=self._window_size)
            self._history[asset_key] = hist
        hist.append(_ProbeSample(ok=ok, latency_ms=latency_ms))

        latencies = sorted(s.latency_ms for s in hist)
        err_count = sum(1 for s in hist if not s.ok)
        err_rate = (err_count / len(hist)) * 100.0
        return [
            ("http.up", 1.0 if ok else 0.0, ""),
            ("http.latency.p50_ms", round(_percentile(latencies, 50.0), 2), "ms"),
            ("http.latency.p95_ms", round(_percentile(latencies, 95.0), 2), "ms"),
            ("http.error.rate_pct", round(err_rate, 2), "%"),
        ]

    async def probe_http_target(
        self, asset_key: str, cfg: ProbeTargetConfig
    ) -> List[Tuple[str, float, str]]:
        start = asyncio.get_running_loop().time()
        diag: Dict[str, str] = {}
        ok = False
        status_code: Optional[int] = None
        ssl_days: Optional[float] = None

        try:
            async with httpx.AsyncClient(
                timeout=cfg.timeout_seconds,
                verify=cfg.verify_ssl,
                follow_redirects=True,
                trust_env=False,
            ) as client:
                resp = await client.request(cfg.method, cfg.target, headers=cfg.headers)
                status_code = resp.status_code
                ok = (
                    status_code == cfg.expected_status
                    if cfg.expected_status > 0
                    else 200 <= status_code < 400
                )
                if not ok:
                    diag["last_error"] = f"HTTP {status_code} (expected {cfg.expected_status})"
        except Exception as exc:
            safe_err = sanitize_url_secrets(str(exc))[:300]
            logger.warning("[Humon] HTTP probe failed for %s: %s", asset_key, safe_err)
            diag["last_error"] = safe_err

        latency_ms = (asyncio.get_running_loop().time() - start) * 1000.0

        # 对 https:// 目标检测 TLS 证书剩余有效期（仅在 verify_ssl 开启时校验链）
        parsed = urlsplit(cfg.target)
        if cfg.check_ssl and cfg.verify_ssl and parsed.scheme.lower() == "https" and parsed.hostname:
            try:
                days, expires_str = await asyncio.to_thread(
                    fetch_ssl_expiry_days,
                    parsed.hostname,
                    parsed.port or 443,
                    cfg.timeout_seconds,
                )
                if days is not None:
                    ssl_days = days
                    diag["ssl_expires_at"] = expires_str
            except Exception as ssl_exc:
                diag.setdefault("ssl_error", str(ssl_exc)[:200])

        self._diagnostics[asset_key] = diag
        metrics = self._record_window_metrics(asset_key, ok=ok, latency_ms=latency_ms)
        if status_code is not None:
            metrics.append(("http.status_code", float(status_code), ""))
        if ssl_days is not None:
            metrics.append(("http.ssl.expiry_days", ssl_days, "d"))
        return metrics

    async def probe_tcp_target(
        self, asset_key: str, cfg: ProbeTargetConfig
    ) -> List[Tuple[str, float, str]]:
        start = asyncio.get_running_loop().time()
        diag: Dict[str, str] = {}
        ok = False

        try:
            target = (cfg.target or "").strip()
            if "://" in target:
                parsed = urlsplit(target)
                host = parsed.hostname or ""
                port = parsed.port or 80
            elif ":" in target:
                host, port_s = target.rsplit(":", 1)
                port = int(port_s.strip())
            else:
                host, port = target, 80

            if not host.strip() or port <= 0 or port > 65535:
                raise ValueError(f"Invalid TCP target: {target!r}")

            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host.strip(), port),
                timeout=cfg.timeout_seconds,
            )
            ok = True
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            _ = reader
        except Exception as exc:
            safe_err = sanitize_url_secrets(str(exc))[:300]
            logger.warning("[Humon] TCP probe failed for %s: %s", asset_key, safe_err)
            diag["last_error"] = safe_err

        latency_ms = (asyncio.get_running_loop().time() - start) * 1000.0
        self._diagnostics[asset_key] = diag
        return self._record_window_metrics(asset_key, ok=ok, latency_ms=latency_ms)

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = (
            db.query(Asset)
            .filter(Asset.collector_type.in_(["http_probe", "tcp_probe"]), Asset.target != "")
            .all()
        )
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        sem = asyncio.Semaphore(16)

        async def _run_one(asset: Asset) -> Tuple[Asset, List[Tuple[str, float, str]]]:
            cfg = self._configs.get(asset.asset_key) or ProbeTargetConfig(
                collector_type=asset.collector_type, target=asset.target
            )
            async with sem:
                if asset.collector_type == "tcp_probe":
                    return asset, await self.probe_tcp_target(asset.asset_key, cfg)
                return asset, await self.probe_http_target(asset.asset_key, cfg)

        results = await asyncio.gather(*(_run_one(a) for a in assets), return_exceptions=True)
        for item in results:
            if isinstance(item, Exception):
                logger.warning("[Humon] Probe task failed unexpectedly: %s", item)
                continue
            asset, extracted = item
            vals = {m[0]: m[1] for m in extracted}
            if vals.get("http.up", 0.0) >= 1.0:
                asset.last_seen_at = now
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

        written = store.write_batch(db, records)
        db.commit()
        return written


@dataclass
class _ActuatorSnapshot:
    ts: dt.datetime
    req_total: float
    err_total: float
    req_sum_s: float
    gc_count: float
    gc_sum_s: float


def _parse_actuator_urls(yaml_data: Dict[str, Any]) -> Dict[str, str]:
    urls: Dict[str, str] = {}
    assets_cfg = yaml_data.get("assets") if isinstance(yaml_data, dict) else None
    if isinstance(assets_cfg, list):
        for item in assets_cfg:
            if not isinstance(item, dict):
                continue
            if str(item.get("collector_type", "")).strip() != "spring_actuator":
                continue
            key = str(item.get("asset_key", "")).strip()
            target = str(item.get("target") or "").strip()
            if key and target:
                urls[key] = target
    return urls


class SpringActuatorCollector:
    """Pull 模式抓取 Spring Boot Actuator (/actuator/prometheus)，提取 JVM 堆内存、GC 暂停、线程及 HTTP 黄金指标。"""

    def __init__(
        self,
        timeout_seconds: float = 5.0,
        scrape_urls: Optional[Dict[str, str]] = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._scrape_urls: Dict[str, str] = dict(scrape_urls or {})
        self._prev: Dict[str, _ActuatorSnapshot] = {}
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    @classmethod
    def from_yaml(
        cls, yaml_data: Dict[str, Any], timeout_seconds: float = 5.0
    ) -> "SpringActuatorCollector":
        return cls(timeout_seconds=timeout_seconds, scrape_urls=_parse_actuator_urls(yaml_data))

    def reload_from_yaml(self, yaml_data: Dict[str, Any]) -> None:
        self._scrape_urls = _parse_actuator_urls(yaml_data)

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

    def extract_metrics(
        self, asset_key: str, text: str, collected_at: Optional[dt.datetime] = None
    ) -> List[Tuple[str, float, str]]:
        ts = collected_at or utcnow()
        samples = parse_prometheus_text(text)

        heap_used = 0.0
        heap_max = 0.0
        threads_live: Optional[float] = None
        gc_count = 0.0
        gc_sum_s = 0.0
        gc_max_s: Optional[float] = None
        req_total = 0.0
        err_total = 0.0
        req_sum_s = 0.0
        req_max_s: Optional[float] = None

        for s in samples:
            if s.name == "jvm_memory_used_bytes" and s.labels.get("area") == "heap":
                heap_used += s.value
            elif s.name == "jvm_memory_max_bytes" and s.labels.get("area") == "heap" and s.value > 0:
                heap_max += s.value
            elif s.name == "jvm_threads_live_threads":
                threads_live = s.value
            elif s.name == "jvm_gc_pause_seconds_count":
                gc_count += s.value
            elif s.name == "jvm_gc_pause_seconds_sum":
                gc_sum_s += s.value
            elif s.name == "jvm_gc_pause_seconds_max":
                gc_max_s = max(gc_max_s or 0.0, s.value)
            elif s.name == "http_server_requests_seconds_count":
                req_total += s.value
                status_str = s.labels.get("status", "")
                if status_str.startswith("5"):
                    err_total += s.value
            elif s.name == "http_server_requests_seconds_sum":
                req_sum_s += s.value
            elif s.name == "http_server_requests_seconds_max":
                req_max_s = max(req_max_s or 0.0, s.value)

        results: List[Tuple[str, float, str]] = [("http.up", 1.0, "")]
        if heap_max > 0:
            heap_pct = max(0.0, min(100.0, (heap_used / heap_max) * 100.0))
            results.append(("jvm.heap.usage_pct", round(heap_pct, 2), "%"))
        if threads_live is not None:
            results.append(("jvm.threads.live", round(threads_live, 0), ""))

        prev = self._prev.get(asset_key)
        curr = _ActuatorSnapshot(
            ts=ts,
            req_total=req_total,
            err_total=err_total,
            req_sum_s=req_sum_s,
            gc_count=gc_count,
            gc_sum_s=gc_sum_s,
        )
        self._prev[asset_key] = curr

        if prev is not None:
            dt_sec = (curr.ts - prev.ts).total_seconds()
            if dt_sec > 0:
                d_req = curr.req_total - prev.req_total
                d_err = curr.err_total - prev.err_total
                d_sum = curr.req_sum_s - prev.req_sum_s
                if d_req >= 0:
                    results.append(("http.req.rate", round(d_req / dt_sec, 2), "/s"))
                    err_pct = (d_err / d_req) * 100.0 if d_req > 0 and d_err >= 0 else 0.0
                    results.append(("http.error.rate_pct", round(err_pct, 2), "%"))
                    if d_req > 0 and d_sum >= 0:
                        avg_ms = (d_sum / d_req) * 1000.0
                        results.append(("http.latency.p50_ms", round(avg_ms, 2), "ms"))

                d_gc_cnt = curr.gc_count - prev.gc_count
                d_gc_sum = curr.gc_sum_s - prev.gc_sum_s
                if d_gc_cnt > 0 and d_gc_sum >= 0:
                    results.append(("jvm.gc.pause_ms", round((d_gc_sum / d_gc_cnt) * 1000.0, 2), "ms"))
                elif gc_max_s is not None:
                    results.append(("jvm.gc.pause_ms", round(gc_max_s * 1000.0, 2), "ms"))
        elif gc_max_s is not None:
            results.append(("jvm.gc.pause_ms", round(gc_max_s * 1000.0, 2), "ms"))

        if req_max_s is not None:
            results.append(("http.latency.p95_ms", round(req_max_s * 1000.0, 2), "ms"))

        self._diagnostics[asset_key] = {}
        return results

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = (
            db.query(Asset)
            .filter(Asset.collector_type == "spring_actuator", Asset.target != "")
            .all()
        )
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        sem = asyncio.Semaphore(16)
        async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
            async def _scrape_one(asset: Asset) -> Tuple[Asset, Optional[str], Optional[str]]:
                url = self._scrape_urls.get(asset.asset_key) or asset.target
                async with sem:
                    try:
                        resp = await client.get(url)
                        resp.raise_for_status()
                        return asset, resp.text, None
                    except Exception as exc:
                        safe_err = sanitize_url_secrets(str(exc))[:300]
                        logger.warning(
                            "[Humon] spring_actuator scrape failed for %s: %s",
                            asset.asset_key,
                            safe_err,
                        )
                        return asset, None, safe_err

            outcomes = await asyncio.gather(*(_scrape_one(a) for a in assets))
            for asset, body, err_msg in outcomes:
                if body is not None:
                    extracted = self.extract_metrics(asset.asset_key, body, collected_at=now)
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
                else:
                    asset.status = "down"
                    self._diagnostics[asset.asset_key] = {"last_error": err_msg or "Scrape failed"}
                    records.append(
                        MetricRecord(
                            asset_id=asset.id,
                            metric_name="http.up",
                            value=0.0,
                            unit="",
                            collected_at=now,
                        )
                    )

        written = store.write_batch(db, records)
        db.commit()
        return written
