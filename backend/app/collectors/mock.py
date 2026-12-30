from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.collectors.base import AssetSpec, MetricPoint
from app.models import Asset, Environment, LogEntry, utcnow
from app.services.logs import prune_asset_logs_ring
from app.store.base import MetricRecord, MetricStore

_DEMO_JAVA_LOGS: List[Tuple[str, str, str, str]] = [
    (
        "INFO",
        "c.h.order.OrderController",
        "POST /api/v1/orders completed in 42ms orderId=ORD-20261230-8821 status=200",
        "",
    ),
    (
        "DEBUG",
        "c.h.order.repo.OrderMapper",
        "Executing prepared statement selectByOrderNo params=[ORD-20261230-8821] rows=1",
        "",
    ),
    (
        "INFO",
        "c.h.gateway.AccessFilter",
        "Route matched upstream=order-service latency=38ms traceId=7f9c2a104e8b",
        "",
    ),
    (
        "WARN",
        "c.z.hikari.pool.HikariPool",
        "HikariPool-1 - Thread starvation or clock leap detected (active=18/20, pending=4)",
        "",
    ),
    (
        "ERROR",
        "c.h.order.service.PaymentClient",
        "java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 3000ms.",
        "\n".join(
            [
                "java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 3000ms.",
                "\tat com.zaxxer.hikari.pool.HikariPool.createTimeoutException(HikariPool.java:696)",
                "\tat com.zaxxer.hikari.pool.HikariPool.getConnection(HikariPool.java:197)",
                "\tat com.zaxxer.hikari.HikariDataSource.getConnection(HikariDataSource.java:100)",
                "\tat com.humon.order.service.OrderServiceImpl.submitOrder(OrderServiceImpl.java:148)",
                "\tat com.humon.order.controller.OrderController.create(OrderController.java:63)",
                "Caused by: java.net.SocketTimeoutException: connect timed out",
                "\tat java.base/sun.nio.ch.NioSocketImpl.timedFinishConnect(NioSocketImpl.java:546)",
                "\tat java.base/java.net.Socket.connect(Socket.java:633)",
                "\t... 24 common frames omitted",
            ]
        ),
    ),
    (
        "WARN",
        "c.h.order.service.InventoryClient",
        "Retry #2 for SKU-40912 inventory lock took 612ms (threshold=300ms)",
        "",
    ),
    (
        "ERROR",
        "c.h.auth.JwtVerifier",
        "java.lang.NullPointerException: Cannot invoke \"String.startsWith(String)\" because \"authHeader\" is null",
        "\n".join(
            [
                "java.lang.NullPointerException: Cannot invoke \"String.startsWith(String)\" because \"authHeader\" is null",
                "\tat com.humon.auth.JwtVerifier.extractBearer(JwtVerifier.java:84)",
                "\tat com.humon.auth.AuthInterceptor.preHandle(AuthInterceptor.java:41)",
                "\tat org.springframework.web.servlet.HandlerExecutionChain.applyPreHandle(HandlerExecutionChain.java:146)",
                "\tat org.springframework.web.servlet.DispatcherServlet.doDispatch(DispatcherServlet.java:1084)",
            ]
        ),
    ),
]


@dataclass
class AnomalyOverride:
    value: float
    expires_at: dt.datetime


class MockCollector:
    """中性开源演示采集器，生成逼真周期波动并支持一键注入异常以测试告警闭环。"""

    def __init__(self) -> None:
        self._overrides: Dict[Tuple[str, str], AnomalyOverride] = {}
        self._specs: List[AssetSpec] = [
            # Production - Infra
            AssetSpec(
                asset_key="mock-prod-web-01",
                env_code="prod",
                category="infra",
                asset_type="host",
                name="web-01",
                target="10.0.0.11",
                collector_type="mock",
                labels={"role": "web", "zone": "az-a", "os": "linux"},
            ),
            AssetSpec(
                asset_key="mock-prod-app-02",
                env_code="prod",
                category="infra",
                asset_type="host",
                name="app-02",
                target="10.0.0.12",
                collector_type="mock",
                labels={"role": "app", "zone": "az-b", "os": "linux"},
            ),
            AssetSpec(
                asset_key="mock-prod-worker-03",
                env_code="prod",
                category="infra",
                asset_type="container",
                name="worker-pool-03",
                target="10.0.0.13",
                collector_type="mock",
                labels={"role": "worker", "zone": "az-a", "runtime": "docker"},
            ),
            # Production - DB & Middleware
            AssetSpec(
                asset_key="mock-prod-mysql-01",
                env_code="prod",
                category="db",
                asset_type="mysql",
                name="mysql-primary",
                target="10.0.0.21:3306",
                collector_type="mock",
                labels={"engine": "mysql", "role": "primary", "tier": "core"},
            ),
            AssetSpec(
                asset_key="mock-prod-mysql-02",
                env_code="prod",
                category="db",
                asset_type="mysql",
                name="mysql-replica-01",
                target="10.0.0.23:3306",
                collector_type="mock",
                labels={"engine": "mysql", "role": "replica", "tier": "core"},
            ),
            AssetSpec(
                asset_key="mock-prod-redis-01",
                env_code="prod",
                category="db",
                asset_type="redis",
                name="redis-cache-01",
                target="10.0.0.22:6379",
                collector_type="mock",
                labels={"engine": "redis", "role": "cache", "tier": "core"},
            ),
            # Production - Services
            AssetSpec(
                asset_key="mock-prod-api-gw",
                env_code="prod",
                category="service",
                asset_type="http",
                name="api-gateway",
                target="http://api-gw.example.internal/health",
                collector_type="mock",
                labels={"team": "platform", "version": "v2.4.1", "tier": "edge"},
            ),
            AssetSpec(
                asset_key="mock-prod-order-svc",
                env_code="prod",
                category="service",
                asset_type="http",
                name="order-service",
                target="http://order.example.internal/health",
                collector_type="mock",
                labels={"team": "commerce", "version": "v1.18.0", "tier": "core"},
            ),
            # Staging
            AssetSpec(
                asset_key="mock-stg-app-01",
                env_code="staging",
                category="infra",
                asset_type="host",
                name="stg-app-01",
                target="10.0.1.11",
                collector_type="mock",
                labels={"role": "app", "zone": "az-a", "os": "linux"},
            ),
            AssetSpec(
                asset_key="mock-stg-mysql-01",
                env_code="staging",
                category="db",
                asset_type="mysql",
                name="stg-mysql-01",
                target="10.0.1.21:3306",
                collector_type="mock",
                labels={"engine": "mysql", "role": "standalone"},
            ),
            AssetSpec(
                asset_key="mock-stg-api-gw",
                env_code="staging",
                category="service",
                asset_type="http",
                name="stg-api-gateway",
                target="http://stg-api.example.internal/health",
                collector_type="mock",
                labels={"team": "platform", "version": "v2.5.0-rc1"},
            ),
            # Development
            AssetSpec(
                asset_key="mock-dev-box-01",
                env_code="dev",
                category="infra",
                asset_type="host",
                name="dev-runner-01",
                target="10.0.2.11",
                collector_type="mock",
                labels={"role": "ci", "zone": "az-b", "os": "linux"},
            ),
            AssetSpec(
                asset_key="mock-dev-svc-01",
                env_code="dev",
                category="service",
                asset_type="http",
                name="dev-auth-service",
                target="http://dev-auth.example.internal/health",
                collector_type="mock",
                labels={"team": "identity", "version": "main-a1b2c3"},
            ),
        ]

    def inject_anomaly(
        self, asset_key: str, metric_name: str, value: float, duration_seconds: int = 120
    ) -> dt.datetime:
        expires_at = utcnow() + dt.timedelta(seconds=max(10, duration_seconds))
        self._overrides[(asset_key, metric_name)] = AnomalyOverride(
            value=float(value), expires_at=expires_at
        )
        return expires_at

    def clear_anomaly(self, asset_key: str, metric_name: Optional[str] = None) -> None:
        keys = [
            k
            for k in self._overrides
            if k[0] == asset_key and (metric_name is None or k[1] == metric_name)
        ]
        for k in keys:
            self._overrides.pop(k, None)

    def ensure_assets(self, db: Session) -> Dict[str, Asset]:
        """确保演示资产存在并返回 asset_key -> Asset 映射。"""
        env_by_code = {e.code: e for e in db.query(Environment).all()}
        asset_map: Dict[str, Asset] = {}
        for spec in self._specs:
            env = env_by_code.get(spec.env_code)
            if env is None:
                env = Environment(
                    code=spec.env_code,
                    name=spec.env_code.title(),
                    region="region-a",
                    source="config",
                )
                db.add(env)
                db.flush()
                env_by_code[spec.env_code] = env

            asset = db.query(Asset).filter(Asset.asset_key == spec.asset_key).first()
            if asset is None:
                asset = Asset(
                    asset_key=spec.asset_key,
                    env_id=env.id,
                    category=spec.category,
                    asset_type=spec.asset_type,
                    name=spec.name,
                    target=spec.target,
                    collector_type="mock",
                    status="healthy",
                    source="config",
                    last_seen_at=utcnow(),
                )
                asset.labels = spec.labels
                db.add(asset)
                db.flush()
            asset_map[spec.asset_key] = asset
        db.commit()
        return asset_map

    def _generate_for_spec(self, spec: AssetSpec, ts: dt.datetime, phase: float) -> List[MetricPoint]:
        seed_offset = sum(ord(ch) for ch in spec.asset_key) % 17
        wave = math.sin(phase + seed_offset * 0.4)
        jitter = random.uniform(-1.5, 1.5)
        is_prod = spec.env_code == "prod"

        raw: List[Tuple[str, float, str]] = []
        if spec.category == "infra":
            base_cpu = 42.0 if is_prod else 24.0
            base_mem = 61.0 if is_prod else 44.0
            root_pct = max(15.0, min(88.0, (44.0 if is_prod else 32.0) + (seed_offset % 5) * 2.4))
            root_total_gb = 100.0 if is_prod else 60.0
            data_mount = "/data" if spec.asset_type == "host" else "/var/lib/app"
            data_pct = max(18.0, min(92.0, (62.0 if is_prod else 41.0) + (seed_offset % 4) * 3.5))
            data_total_gb = 500.0 if is_prod else 200.0
            cpu = max(3.0, min(98.0, base_cpu + wave * 12.0 + jitter * 2.0))
            mem = max(10.0, min(96.0, base_mem + wave * 5.0 + jitter))
            disk_max = max(root_pct, data_pct)
            load_1m = max(0.1, round((cpu / 100.0) * 4.2 + random.uniform(-0.15, 0.2), 2))
            rx_kbps = max(20.0, 950.0 + wave * 280.0 + random.uniform(-50, 80))
            tx_kbps = max(15.0, 620.0 + wave * 190.0 + random.uniform(-40, 60))
            raw = [
                ("infra.cpu.usage_pct", cpu, "%"),
                ("infra.mem.usage_pct", mem, "%"),
                ("infra.disk.usage_pct", disk_max, "%"),
                ("infra.disk.usage_pct[/]", root_pct, "%"),
                ("infra.disk.used_gb[/]", root_total_gb * root_pct / 100.0, "GB"),
                ("infra.disk.total_gb[/]", root_total_gb, "GB"),
                (f"infra.disk.usage_pct[{data_mount}]", data_pct, "%"),
                (f"infra.disk.used_gb[{data_mount}]", data_total_gb * data_pct / 100.0, "GB"),
                (f"infra.disk.total_gb[{data_mount}]", data_total_gb, "GB"),
                ("infra.disk.inode_pct", round(max(6.0, root_pct * 0.45), 2), "%"),
                ("infra.disk.io_util_pct", round(max(2.0, 14.0 + abs(wave) * 18.0), 2), "%"),
                ("infra.disk.iops", round(max(10.0, 180.0 + abs(wave) * 140.0), 2), "/s"),
                ("infra.load.1m", load_1m, ""),
                ("infra.net.rx_kbps", rx_kbps, "kbps"),
                ("infra.net.tx_kbps", tx_kbps, "kbps"),
                ("infra.node.up", 1.0, ""),
            ]
        elif spec.category == "db":
            is_redis = spec.asset_type == "redis"
            is_replica = spec.labels.get("role") == "replica"
            conn_active = max(5.0, (140.0 if is_prod else 35.0) + wave * 25.0 + jitter * 3.0)
            conn_pct = min(98.0, max(5.0, conn_active / 3.0))
            slow_q = 0.0 if is_redis else max(0.0, 1.4 + wave * 1.1 + random.uniform(-0.3, 0.5))
            qps = max(40.0, (1850.0 if is_redis else 620.0) + wave * 210.0 + random.uniform(-30, 40))
            hit_pct = min(99.9, max(82.0, (98.4 if is_redis else 94.2) + wave * 0.8))
            raw = [
                ("db.connections.active", conn_active, "conn"),
                ("db.connections.usage_pct", conn_pct, "%"),
                ("db.slow_queries.rate", slow_q, "/min"),
                ("db.qps", qps, "qps"),
                ("db.cache.hit_pct", hit_pct, "%"),
                ("db.up", 1.0, ""),
            ]
            if not is_redis:
                threads_running = max(1.0, round((3.0 if is_prod else 1.0) + abs(wave) * 3.0, 0))
                raw.extend(
                    [
                        ("db.threads.running", threads_running, ""),
                        ("db.locks.waiting", 0.0, ""),
                        ("db.deadlocks.rate", 0.0, "/m"),
                    ]
                )
            else:
                raw.extend(
                    [
                        ("db.mem.usage_pct", round(max(15.0, min(92.0, 54.0 + wave * 6.0)), 2), "%"),
                        ("db.mem.frag_ratio", round(1.08 + abs(wave) * 0.08, 2), ""),
                        ("db.blocked_clients", 0.0, ""),
                    ]
                )
            # 仅真正配置了主从的从库上报复制状态与延迟指标，单机/主库/Redis 不产生主从指标
            if is_replica:
                rep_lag = max(0.0, 0.45 + abs(wave) * 0.6 + random.uniform(0, 0.25))
                raw.extend(
                    [
                        ("db.replication.io_running", 1.0, ""),
                        ("db.replication.sql_running", 1.0, ""),
                        ("db.replication.lag_s", rep_lag, "s"),
                    ]
                )
        else:
            req_rate = max(10.0, (420.0 if is_prod else 85.0) + wave * 95.0 + random.uniform(-15, 20))
            err_rate = max(0.0, min(100.0, 0.35 + abs(wave) * 0.4 + random.uniform(-0.1, 0.2)))
            p50 = max(4.0, 22.0 + wave * 6.0 + jitter)
            p95 = max(p50 + 8.0, 74.0 + wave * 18.0 + jitter * 2.5)
            raw = [
                ("http.up", 1.0, ""),
                ("http.req.rate", req_rate, "req/s"),
                ("http.error.rate_pct", err_rate, "%"),
                ("http.latency.p50_ms", p50, "ms"),
                ("http.latency.p95_ms", p95, "ms"),
                ("service.restarts.1h", 0.0, ""),
            ]

        points: List[MetricPoint] = []
        now = utcnow()
        for metric_name, val, unit in raw:
            override = self._overrides.get((spec.asset_key, metric_name))
            if override is not None:
                if override.expires_at > now:
                    val = override.value
                else:
                    self._overrides.pop((spec.asset_key, metric_name), None)
            points.append(
                MetricPoint(
                    asset_key=spec.asset_key,
                    metric_name=metric_name,
                    value=round(val, 2),
                    unit=unit,
                    collected_at=ts,
                )
            )
        return points

    def seed_history(self, db: Session, store: MetricStore, minutes: int = 30) -> int:
        """首次启动时回填近期演示历史点，确保面板打开即有完整趋势曲线。"""
        asset_map = self.ensure_assets(db)
        if not asset_map:
            return 0
        latest = store.query_latest_by_assets(db, [a.id for a in asset_map.values()])
        if latest:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        steps = max(6, minutes // 2)
        for idx in range(steps):
            ts = now - dt.timedelta(minutes=(steps - idx) * 2)
            phase = idx * 0.35
            for spec in self._specs:
                asset = asset_map[spec.asset_key]
                for pt in self._generate_for_spec(spec, ts, phase):
                    records.append(
                        MetricRecord(
                            asset_id=asset.id,
                            metric_name=pt.metric_name,
                            value=pt.value,
                            unit=pt.unit,
                            collected_at=pt.collected_at,
                        )
                    )
        written = store.write_batch(db, records)
        self._emit_service_logs(db, asset_map, now)
        db.commit()
        return written

    def _emit_service_logs(
        self, db: Session, asset_map: Dict[str, Asset], now: dt.datetime
    ) -> None:
        """为演示服务生成 Java / Spring Boot 示例日志（含多行堆栈），并限制单服务演示日志条数。"""
        for spec in self._specs:
            if spec.category != "service":
                continue
            asset = asset_map.get(spec.asset_key)
            if asset is None:
                continue
            existing = db.query(LogEntry.id).filter(LogEntry.asset_id == asset.id).first()
            if existing is None:
                # 首次回填近期 14 条混合级别日志，确保打开即有完整排障体验
                seed_rows: List[LogEntry] = []
                for idx in range(14):
                    level, logger_name, msg, stack = _DEMO_JAVA_LOGS[idx % len(_DEMO_JAVA_LOGS)]
                    seed_rows.append(
                        LogEntry(
                            asset_id=asset.id,
                            source="app.log",
                            level=level,
                            logger_name=logger_name,
                            message=msg,
                            stack_trace=stack,
                            logged_at=now - dt.timedelta(minutes=(14 - idx) * 2),
                        )
                    )
                db.add_all(seed_rows)
                db.flush()
            else:
                # 每轮采样追加 1 条最新日志，方便体验实时 tail 刷新
                pick = random.choices(
                    _DEMO_JAVA_LOGS, weights=[40, 20, 25, 8, 2, 4, 1], k=1
                )[0]
                level, logger_name, msg, stack = pick
                db.add(
                    LogEntry(
                        asset_id=asset.id,
                        source="app.log",
                        level=level,
                        logger_name=logger_name,
                        message=msg,
                        stack_trace=stack,
                        logged_at=now,
                    )
                )
                db.flush()
                prune_asset_logs_ring(db, asset.id, 300)

    def collect_once(self, db: Session, store: MetricStore) -> int:
        asset_map = self.ensure_assets(db)
        now = utcnow()
        phase = now.timestamp() / 90.0
        records: List[MetricRecord] = []
        for spec in self._specs:
            asset = asset_map[spec.asset_key]
            pts = self._generate_for_spec(spec, now, phase)
            asset.last_seen_at = now
            # 根据关键指标刷新资产即时健康态
            vals = {p.metric_name: p.value for p in pts}
            asset.status = derive_asset_status(asset.category, vals)
            for pt in pts:
                records.append(
                    MetricRecord(
                        asset_id=asset.id,
                        metric_name=pt.metric_name,
                        value=pt.value,
                        unit=pt.unit,
                        collected_at=pt.collected_at,
                    )
                )
        written = store.write_batch(db, records)
        self._emit_service_logs(db, asset_map, now)
        db.commit()
        return written

    def _emit_service_logs(
        self, db: Session, asset_map: Dict[str, Asset], now: dt.datetime
    ) -> None:
        """为演示服务生成 Java / Spring Boot 示例日志（含多行堆栈），并限制单服务演示日志条数。"""
        for spec in self._specs:
            if spec.category != "service":
                continue
            asset = asset_map.get(spec.asset_key)
            if asset is None:
                continue
            existing = db.query(LogEntry.id).filter(LogEntry.asset_id == asset.id).first()
            if existing is None:
                # 首次回填近期 14 条混合级别日志，确保打开即有完整排障体验
                seed_rows: List[LogEntry] = []
                for idx in range(14):
                    level, logger_name, msg, stack = _DEMO_JAVA_LOGS[idx % len(_DEMO_JAVA_LOGS)]
                    seed_rows.append(
                        LogEntry(
                            asset_id=asset.id,
                            source="app.log",
                            level=level,
                            logger_name=logger_name,
                            message=msg,
                            stack_trace=stack,
                            logged_at=now - dt.timedelta(minutes=(14 - idx) * 2),
                        )
                    )
                db.add_all(seed_rows)
                db.flush()
            else:
                # 每轮采样追加 1 条最新日志，方便体验实时 tail 刷新
                pick = random.choices(
                    _DEMO_JAVA_LOGS, weights=[40, 20, 25, 8, 2, 4, 1], k=1
                )[0]
                level, logger_name, msg, stack = pick
                db.add(
                    LogEntry(
                        asset_id=asset.id,
                        source="app.log",
                        level=level,
                        logger_name=logger_name,
                        message=msg,
                        stack_trace=stack,
                        logged_at=now,
                    )
                )
                db.flush()
                prune_asset_logs_ring(db, asset.id, 300)


def derive_asset_status(category: str, metrics: Dict[str, float]) -> str:
    """根据标准黄金信号快速推导资产健康状态。"""
    if category == "infra":
        if metrics.get("infra.node.up", 1.0) <= 0:
            return "down"
        if (
            metrics.get("infra.cpu.usage_pct", 0.0) >= 85.0
            or metrics.get("infra.mem.usage_pct", 0.0) >= 90.0
            or metrics.get("infra.disk.usage_pct", 0.0) >= 90.0
            or metrics.get("infra.disk.inode_pct", 0.0) >= 90.0
            or ("infra.proc.up" in metrics and metrics["infra.proc.up"] < 1.0)
        ):
            return "critical"
        if (
            metrics.get("infra.cpu.usage_pct", 0.0) >= 70.0
            or metrics.get("infra.mem.usage_pct", 0.0) >= 80.0
            or metrics.get("infra.disk.usage_pct", 0.0) >= 80.0
            or metrics.get("infra.disk.inode_pct", 0.0) >= 80.0
            or metrics.get("infra.disk.io_util_pct", 0.0) >= 90.0
        ):
            return "warning"
        return "healthy"

    if category == "db":
        if metrics.get("db.up", 1.0) <= 0:
            return "down"
        if (
            metrics.get("db.connections.usage_pct", 0.0) >= 85.0
            or metrics.get("db.mem.usage_pct", 0.0) >= 90.0
            or metrics.get("db.replication.lag_s", 0.0) >= 10.0
            or metrics.get("db.locks.waiting", 0.0) >= 10.0
            or (
                "db.replication.io_running" in metrics
                and metrics["db.replication.io_running"] < 1.0
            )
            or (
                "db.replication.sql_running" in metrics
                and metrics["db.replication.sql_running"] < 1.0
            )
        ):
            return "critical"
        if (
            metrics.get("db.connections.usage_pct", 0.0) >= 70.0
            or metrics.get("db.mem.usage_pct", 0.0) >= 80.0
            or metrics.get("db.replication.lag_s", 0.0) >= 3.0
            or metrics.get("db.slow_queries.rate", 0.0) >= 10.0
            or metrics.get("db.locks.waiting", 0.0) >= 3.0
            or metrics.get("db.blocked_clients", 0.0) >= 5.0
            or ("db.cache.hit_pct" in metrics and metrics["db.cache.hit_pct"] < 85.0)
        ):
            return "warning"
        return "healthy"

    if metrics.get("http.up", 1.0) <= 0:
        return "down"
    if (
        metrics.get("http.error.rate_pct", 0.0) >= 5.0
        or metrics.get("http.latency.p95_ms", 0.0) >= 500.0
        or metrics.get("jvm.heap.usage_pct", 0.0) >= 90.0
        or ("http.ssl.expiry_days" in metrics and metrics["http.ssl.expiry_days"] < 7.0)
    ):
        return "critical"
    if (
        metrics.get("http.error.rate_pct", 0.0) >= 1.5
        or metrics.get("http.latency.p95_ms", 0.0) >= 250.0
        or metrics.get("jvm.heap.usage_pct", 0.0) >= 80.0
        or ("http.ssl.expiry_days" in metrics and metrics["http.ssl.expiry_days"] < 15.0)
    ):
        return "warning"
    return "healthy"
