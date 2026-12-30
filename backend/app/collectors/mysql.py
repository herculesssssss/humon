from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlsplit

import httpx
import pymysql
from pymysql.cursors import DictCursor
from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.collectors.node_exporter import parse_prometheus_text
from app.models import Asset, utcnow
from app.services.wecom import sanitize_url_secrets
from app.store.base import MetricRecord, MetricStore

logger = logging.getLogger("humon.mysql")


@dataclass
class MySQLTargetConfig:
    host: str
    port: int = 3306
    user: str = ""
    password: str = ""
    connect_timeout: float = 5.0
    ssl: bool = False


@dataclass
class _MySQLCounterSnapshot:
    ts: dt.datetime
    questions: Optional[float]
    transactions: Optional[float]
    slow_queries: Optional[float]
    bp_read_requests: Optional[float]
    bp_reads: Optional[float]
    deadlocks: Optional[float] = None


@dataclass
class _ReplicationSnapshot:
    io_running: float
    sql_running: float
    lag_s: Optional[float] = None
    source_host: str = ""
    error: str = ""


def _to_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return None if num != num else num  # 过滤 NaN


def _parse_yes_no(val: Any) -> float:
    if isinstance(val, (int, float)):
        return 1.0 if float(val) >= 1.0 else 0.0
    return 1.0 if str(val or "").strip().lower() == "yes" else 0.0


def _compute_mysql_metrics(
    cache: Dict[str, _MySQLCounterSnapshot],
    asset_key: str,
    ts: dt.datetime,
    up: bool,
    threads_connected: Optional[float],
    max_connections: Optional[float],
    threads_running: Optional[float],
    questions: Optional[float],
    transactions: Optional[float],
    slow_queries: Optional[float],
    bp_read_requests: Optional[float],
    bp_reads: Optional[float],
    replication: Optional[_ReplicationSnapshot],
    row_lock_current_waits: Optional[float] = None,
    row_lock_time_avg_ms: Optional[float] = None,
    deadlocks: Optional[float] = None,
) -> List[Tuple[str, float, str]]:
    """统一计算 MySQL 实例、锁竞争与主从复制指标，供直连与 mysqld_exporter 共用。"""
    if not up:
        return [("db.up", 0.0, "")]

    results: List[Tuple[str, float, str]] = [("db.up", 1.0, "")]

    if threads_connected is not None:
        results.append(("db.connections.active", round(threads_connected, 2), ""))
        if max_connections is not None and max_connections > 0:
            usage_pct = max(0.0, min(100.0, (threads_connected / max_connections) * 100.0))
            results.append(("db.connections.usage_pct", round(usage_pct, 2), "%"))

    if threads_running is not None:
        results.append(("db.threads.running", round(threads_running, 2), ""))

    if row_lock_current_waits is not None:
        results.append(("db.locks.waiting", round(max(0.0, row_lock_current_waits), 2), ""))
    if row_lock_time_avg_ms is not None:
        results.append(("db.locks.wait_avg_ms", round(max(0.0, row_lock_time_avg_ms), 2), "ms"))

    prev = cache.get(asset_key)
    curr = _MySQLCounterSnapshot(
        ts=ts,
        questions=questions,
        transactions=transactions,
        slow_queries=slow_queries,
        bp_read_requests=bp_read_requests,
        bp_reads=bp_reads,
        deadlocks=deadlocks,
    )
    cache[asset_key] = curr

    dt_sec = (curr.ts - prev.ts).total_seconds() if prev is not None else 0.0
    if prev is not None and dt_sec > 0:
        if curr.questions is not None and prev.questions is not None:
            delta_q = curr.questions - prev.questions
            if delta_q >= 0:
                results.append(("db.qps", round(delta_q / dt_sec, 2), "/s"))
        if curr.transactions is not None and prev.transactions is not None:
            delta_t = curr.transactions - prev.transactions
            if delta_t >= 0:
                results.append(("db.tps", round(delta_t / dt_sec, 2), "/s"))
        if curr.slow_queries is not None and prev.slow_queries is not None:
            delta_slow = curr.slow_queries - prev.slow_queries
            if delta_slow >= 0:
                results.append(("db.slow_queries.rate", round((delta_slow / dt_sec) * 60.0, 2), "/m"))
        if curr.deadlocks is not None and prev.deadlocks is not None:
            delta_dl = curr.deadlocks - prev.deadlocks
            if delta_dl >= 0:
                results.append(("db.deadlocks.rate", round((delta_dl / dt_sec) * 60.0, 2), "/m"))

    # InnoDB 缓冲池命中率：有前值且有新读请求时优先用窗口增量，否则用累计比值
    hit_pct: Optional[float] = None
    if (
        prev is not None
        and curr.bp_read_requests is not None
        and prev.bp_read_requests is not None
        and curr.bp_reads is not None
        and prev.bp_reads is not None
    ):
        delta_req = curr.bp_read_requests - prev.bp_read_requests
        delta_reads = curr.bp_reads - prev.bp_reads
        if delta_req > 0 and delta_reads >= 0:
            hit_pct = max(0.0, min(100.0, (1.0 - delta_reads / delta_req) * 100.0))
    if hit_pct is None and bp_read_requests is not None and bp_read_requests > 0 and bp_reads is not None:
        hit_pct = max(0.0, min(100.0, (1.0 - bp_reads / bp_read_requests) * 100.0))
    if hit_pct is not None:
        results.append(("db.cache.hit_pct", round(hit_pct, 2), "%"))

    if replication is not None:
        results.append(("db.replication.io_running", replication.io_running, ""))
        results.append(("db.replication.sql_running", replication.sql_running, ""))
        if replication.lag_s is not None:
            results.append(("db.replication.lag_s", round(max(0.0, replication.lag_s), 2), "s"))

    return results


def _parse_mysql_target_config(item: Dict[str, Any]) -> Optional[MySQLTargetConfig]:
    """从 config.yaml 单条资产配置解析 MySQL 连接参数（密码仅保存在内存中）。"""
    raw_target = str(item.get("target") or "").strip()
    mysql_cfg = item.get("mysql") if isinstance(item.get("mysql"), dict) else {}

    host = ""
    port = 3306
    user = ""
    password = ""

    if raw_target:
        if "://" in raw_target:
            parsed = urlsplit(raw_target)
            host = parsed.hostname or ""
            port = parsed.port or 3306
            user = unquote(parsed.username or "")
            password = unquote(parsed.password or "")
        else:
            if ":" in raw_target:
                h, p = raw_target.rsplit(":", 1)
                host = h.strip()
                try:
                    port = int(p.strip())
                except ValueError:
                    port = 3306
            else:
                host = raw_target

    if mysql_cfg.get("host"):
        host = str(mysql_cfg["host"]).strip()
    if mysql_cfg.get("port") is not None:
        port = int(mysql_cfg["port"])
    if mysql_cfg.get("user"):
        user = str(mysql_cfg["user"]).strip()
    if mysql_cfg.get("password"):
        password = str(mysql_cfg["password"])
    elif mysql_cfg.get("password_env"):
        password = os.getenv(str(mysql_cfg["password_env"]).strip(), "")

    if not host:
        return None

    return MySQLTargetConfig(
        host=host,
        port=port,
        user=user,
        password=password,
        connect_timeout=float(mysql_cfg.get("connect_timeout", 5.0)),
        ssl=bool(mysql_cfg.get("ssl", False)),
    )


class MySQLCollector:
    """直连 MySQL 只读采集器：支持实例性能指标及 MySQL 5.7/8.0+ 主从复制状态监控。"""

    def __init__(self, target_configs: Optional[Dict[str, MySQLTargetConfig]] = None) -> None:
        self._configs: Dict[str, MySQLTargetConfig] = dict(target_configs or {})
        self._prev: Dict[str, _MySQLCounterSnapshot] = {}
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    @classmethod
    def from_yaml(cls, yaml_data: Dict[str, Any]) -> "MySQLCollector":
        inst = cls()
        inst.reload_from_yaml(yaml_data)
        return inst

    def reload_from_yaml(self, yaml_data: Dict[str, Any]) -> None:
        configs: Dict[str, MySQLTargetConfig] = {}
        assets_cfg = yaml_data.get("assets") if isinstance(yaml_data, dict) else None
        if isinstance(assets_cfg, list):
            for item in assets_cfg:
                if not isinstance(item, dict):
                    continue
                if str(item.get("collector_type", "")).strip() != "mysql":
                    continue
                asset_key = str(item.get("asset_key", "")).strip()
                if not asset_key:
                    continue
                cfg = _parse_mysql_target_config(item)
                if cfg is not None:
                    configs[asset_key] = cfg
        self._configs = configs

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

    @staticmethod
    def _query_instance(
        cfg: MySQLTargetConfig,
    ) -> Tuple[Dict[str, str], Dict[str, str], List[Dict[str, Any]], str]:
        """同步执行只读 SQL 采集，调用方需放入线程执行以避免阻塞事件循环。"""
        connect_kwargs: Dict[str, Any] = {
            "host": cfg.host,
            "port": cfg.port,
            "user": cfg.user,
            "password": cfg.password,
            "connect_timeout": cfg.connect_timeout,
            "read_timeout": cfg.connect_timeout,
            "write_timeout": cfg.connect_timeout,
            "cursorclass": DictCursor,
        }
        if cfg.ssl:
            connect_kwargs["ssl"] = {}

        conn = pymysql.connect(**connect_kwargs)
        try:
            with conn.cursor() as cur:
                cur.execute("SHOW GLOBAL STATUS")
                status_map: Dict[str, str] = {}
                for row in cur.fetchall():
                    k = str(row.get("Variable_name") or "").lower()
                    if k:
                        status_map[k] = str(row.get("Value") or "")

                cur.execute(
                    "SHOW GLOBAL VARIABLES WHERE Variable_name IN "
                    "('max_connections', 'version', 'read_only', 'super_read_only')"
                )
                variables_map: Dict[str, str] = {}
                for row in cur.fetchall():
                    k = str(row.get("Variable_name") or "").lower()
                    if k:
                        variables_map[k] = str(row.get("Value") or "")

                replica_rows: List[Dict[str, Any]] = []
                replica_note = ""
                try:
                    cur.execute("SHOW REPLICA STATUS")
                    replica_rows = list(cur.fetchall())
                except (pymysql.err.ProgrammingError, pymysql.err.OperationalError) as exc:
                    err_code = exc.args[0] if exc.args else 0
                    if err_code == 1064:
                        # MySQL 5.7 / 8.0.21 以下版本回退到 SHOW SLAVE STATUS
                        try:
                            cur.execute("SHOW SLAVE STATUS")
                            replica_rows = list(cur.fetchall())
                        except (pymysql.err.ProgrammingError, pymysql.err.OperationalError) as fallback_exc:
                            fb_code = fallback_exc.args[0] if fallback_exc.args else 0
                            if fb_code == 1227:
                                replica_note = "缺少 REPLICATION CLIENT 权限，未采集主从状态"
                            else:
                                raise
                    elif err_code == 1227:
                        replica_note = "缺少 REPLICATION CLIENT 权限，未采集主从状态"
                    else:
                        raise

                # 若 SHOW GLOBAL STATUS 未直接暴露死锁计数，尝试从 INNODB_METRICS 只读获取
                if "innodb_deadlocks" not in status_map:
                    try:
                        cur.execute(
                            "SELECT COUNT AS cnt FROM information_schema.INNODB_METRICS "
                            "WHERE NAME = 'lock_deadlocks' LIMIT 1"
                        )
                        dl_row = cur.fetchone()
                        if dl_row and dl_row.get("cnt") is not None:
                            status_map["innodb_deadlocks"] = str(dl_row["cnt"])
                    except Exception:
                        pass

                return status_map, variables_map, replica_rows, replica_note
        finally:
            conn.close()

    def extract_from_snapshot(
        self,
        asset_key: str,
        status_map: Dict[str, str],
        variables_map: Dict[str, str],
        replica_rows: List[Dict[str, Any]],
        collected_at: Optional[dt.datetime] = None,
        replica_note: str = "",
    ) -> List[Tuple[str, float, str]]:
        """将原始 SHOW STATUS / VARIABLES / REPLICA STATUS 结果转换为标准指标并更新诊断信息。"""
        ts = collected_at or utcnow()
        s_map = {k.lower(): v for k, v in status_map.items()}
        v_map = {k.lower(): v for k, v in variables_map.items()}

        threads_connected = _to_float(s_map.get("threads_connected"))
        max_connections = _to_float(v_map.get("max_connections"))
        threads_running = _to_float(s_map.get("threads_running"))
        questions = _to_float(s_map.get("questions"))
        if questions is None:
            questions = _to_float(s_map.get("queries"))

        com_commit = _to_float(s_map.get("com_commit"))
        com_rollback = _to_float(s_map.get("com_rollback"))
        transactions = (
            (com_commit or 0.0) + (com_rollback or 0.0)
            if (com_commit is not None or com_rollback is not None)
            else None
        )
        slow_queries = _to_float(s_map.get("slow_queries"))
        bp_read_requests = _to_float(s_map.get("innodb_buffer_pool_read_requests"))
        bp_reads = _to_float(s_map.get("innodb_buffer_pool_reads"))
        row_lock_waits = _to_float(s_map.get("innodb_row_lock_current_waits"))
        row_lock_avg_ms = _to_float(s_map.get("innodb_row_lock_time_avg"))
        deadlocks = _to_float(s_map.get("innodb_deadlocks"))

        diag: Dict[str, str] = {}
        if v_map.get("version"):
            diag["mysql_version"] = v_map["version"]
        if v_map.get("read_only"):
            diag["read_only"] = v_map["read_only"]
        if replica_note:
            diag["replication_note"] = replica_note

        replication: Optional[_ReplicationSnapshot] = None
        if replica_rows:
            io_vals: List[float] = []
            sql_vals: List[float] = []
            lag_vals: List[float] = []
            source_hosts: List[str] = []
            errors: List[str] = []

            for raw_row in replica_rows:
                row = {str(k).lower(): v for k, v in raw_row.items()}
                io_raw = row.get("replica_io_running", row.get("slave_io_running"))
                sql_raw = row.get("replica_sql_running", row.get("slave_sql_running"))
                lag_raw = row.get("seconds_behind_source", row.get("seconds_behind_master"))
                src_host = str(row.get("source_host") or row.get("master_host") or "").strip()
                src_port = row.get("source_port") or row.get("master_port")

                io_vals.append(_parse_yes_no(io_raw))
                sql_vals.append(_parse_yes_no(sql_raw))
                lag_num = _to_float(lag_raw)
                if lag_num is not None:
                    lag_vals.append(lag_num)
                if src_host:
                    source_hosts.append(f"{src_host}:{src_port}" if src_port else src_host)

                io_err = str(row.get("last_io_error") or "").strip()
                sql_err = str(row.get("last_sql_error") or "").strip()
                if io_err:
                    errors.append(f"IO: {io_err}")
                if sql_err:
                    errors.append(f"SQL: {sql_err}")

            # 多通道复制时取最差状态：任意通道断开记 0，延迟取最大值
            io_running = min(io_vals) if io_vals else 0.0
            sql_running = min(sql_vals) if sql_vals else 0.0
            lag_s = max(lag_vals) if lag_vals else None
            err_text = " | ".join(errors)

            if source_hosts:
                diag["source_host"] = ", ".join(source_hosts)
            if err_text:
                diag["replication_error"] = err_text[:400]

            replication = _ReplicationSnapshot(
                io_running=io_running,
                sql_running=sql_running,
                lag_s=lag_s,
                source_host=diag.get("source_host", ""),
                error=diag.get("replication_error", ""),
            )

        self._diagnostics[asset_key] = diag
        return _compute_mysql_metrics(
            cache=self._prev,
            asset_key=asset_key,
            ts=ts,
            up=True,
            threads_connected=threads_connected,
            max_connections=max_connections,
            threads_running=threads_running,
            questions=questions,
            transactions=transactions,
            slow_queries=slow_queries,
            bp_read_requests=bp_read_requests,
            bp_reads=bp_reads,
            replication=replication,
            row_lock_current_waits=row_lock_waits,
            row_lock_time_avg_ms=row_lock_avg_ms,
            deadlocks=deadlocks,
        )

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = db.query(Asset).filter(Asset.collector_type == "mysql").all()
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        sem = asyncio.Semaphore(16)

        async def _probe_asset(
            asset: Asset,
        ) -> Tuple[Asset, Optional[Tuple[Dict[str, str], Dict[str, str], List[Dict[str, Any]], str]], Optional[str]]:
            cfg = self._configs.get(asset.asset_key)
            if cfg is None:
                return asset, None, "缺少 config.yaml 中的 mysql 连接配置"
            async with sem:
                try:
                    data = await asyncio.to_thread(self._query_instance, cfg)
                    return asset, data, None
                except Exception as exc:
                    logger.warning("[Humon] MySQL probe failed for %s: %s", asset.asset_key, exc)
                    return asset, None, str(exc)[:300]

        outcomes = await asyncio.gather(*(_probe_asset(a) for a in assets))
        for asset, data, err_msg in outcomes:
            if data is not None:
                status_map, variables_map, replica_rows, replica_note = data
                extracted = self.extract_from_snapshot(
                    asset.asset_key,
                    status_map=status_map,
                    variables_map=variables_map,
                    replica_rows=replica_rows,
                    collected_at=now,
                    replica_note=replica_note,
                )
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
                self._diagnostics[asset.asset_key] = {"last_error": err_msg or "Connection failed"}
                records.append(
                    MetricRecord(
                        asset_id=asset.id,
                        metric_name="db.up",
                        value=0.0,
                        unit="",
                        collected_at=now,
                    )
                )

        written = store.write_batch(db, records)
        db.commit()
        return written


class MySQLExporterCollector:
    """Pull 模式抓取 Prometheus mysqld_exporter (/metrics)，兼容存量监控体系。"""

    def __init__(
        self,
        timeout_seconds: float = 5.0,
        scrape_urls: Optional[Dict[str, str]] = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._scrape_urls: Dict[str, str] = dict(scrape_urls or {})
        self._prev: Dict[str, _MySQLCounterSnapshot] = {}
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    @classmethod
    def from_yaml(cls, yaml_data: Dict[str, Any], timeout_seconds: float = 5.0) -> "MySQLExporterCollector":
        inst = cls(timeout_seconds=timeout_seconds)
        inst.reload_from_yaml(yaml_data)
        return inst

    def reload_from_yaml(self, yaml_data: Dict[str, Any]) -> None:
        urls: Dict[str, str] = {}
        assets_cfg = yaml_data.get("assets") if isinstance(yaml_data, dict) else None
        if isinstance(assets_cfg, list):
            for item in assets_cfg:
                if not isinstance(item, dict):
                    continue
                if str(item.get("collector_type", "")).strip() != "mysqld_exporter":
                    continue
                asset_key = str(item.get("asset_key", "")).strip()
                raw_target = str(item.get("target") or "").strip()
                if asset_key and raw_target:
                    urls[asset_key] = raw_target
        self._scrape_urls = urls

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

    def extract_metrics(
        self, asset_key: str, text: str, collected_at: Optional[dt.datetime] = None
    ) -> List[Tuple[str, float, str]]:
        """解析 mysqld_exporter 暴露的 Prometheus 指标并转换为统一 db.* 指标。"""
        ts = collected_at or utcnow()
        samples = parse_prometheus_text(text)

        mysql_up: Optional[float] = None
        threads_connected: Optional[float] = None
        max_connections: Optional[float] = None
        threads_running: Optional[float] = None
        questions: Optional[float] = None
        queries_fallback: Optional[float] = None
        com_commit: Optional[float] = None
        com_rollback: Optional[float] = None
        slow_queries: Optional[float] = None
        bp_read_requests: Optional[float] = None
        bp_reads: Optional[float] = None
        row_lock_waits: Optional[float] = None
        row_lock_avg_ms: Optional[float] = None
        deadlocks: Optional[float] = None

        io_vals: List[float] = []
        sql_vals: List[float] = []
        lag_vals: List[float] = []
        mysql_version = ""

        for s in samples:
            name = s.name
            if name == "mysql_up":
                mysql_up = s.value
            elif name == "mysql_version_info" and s.labels.get("version"):
                mysql_version = s.labels["version"]
            elif name == "mysql_global_status_threads_connected":
                threads_connected = s.value
            elif name == "mysql_global_variables_max_connections":
                max_connections = s.value
            elif name == "mysql_global_status_threads_running":
                threads_running = s.value
            elif name == "mysql_global_status_questions":
                questions = s.value
            elif name == "mysql_global_status_queries":
                queries_fallback = s.value
            elif name == "mysql_global_status_commands_total":
                cmd = s.labels.get("command", "").lower()
                if cmd == "commit":
                    com_commit = s.value
                elif cmd == "rollback":
                    com_rollback = s.value
            elif name == "mysql_global_status_com_commit":
                com_commit = s.value
            elif name == "mysql_global_status_com_rollback":
                com_rollback = s.value
            elif name == "mysql_global_status_slow_queries":
                slow_queries = s.value
            elif name == "mysql_global_status_innodb_buffer_pool_read_requests":
                bp_read_requests = s.value
            elif name == "mysql_global_status_innodb_buffer_pool_reads":
                bp_reads = s.value
            elif name == "mysql_global_status_innodb_row_lock_current_waits":
                row_lock_waits = s.value
            elif name == "mysql_global_status_innodb_row_lock_time_avg":
                row_lock_avg_ms = s.value
            elif name in (
                "mysql_global_status_innodb_deadlocks",
                "mysql_info_schema_innodb_metrics_lock_lock_deadlocks_total",
            ):
                deadlocks = s.value
            elif name in (
                "mysql_slave_status_slave_io_running",
                "mysql_slave_status_replica_io_running",
            ):
                io_vals.append(1.0 if s.value >= 1.0 else 0.0)
            elif name in (
                "mysql_slave_status_slave_sql_running",
                "mysql_slave_status_replica_sql_running",
            ):
                sql_vals.append(1.0 if s.value >= 1.0 else 0.0)
            elif name in (
                "mysql_slave_status_seconds_behind_master",
                "mysql_slave_status_seconds_behind_source",
            ):
                lag_vals.append(s.value)

        is_up = True if mysql_up is None else mysql_up >= 1.0
        transactions = (
            (com_commit or 0.0) + (com_rollback or 0.0)
            if (com_commit is not None or com_rollback is not None)
            else None
        )

        replication: Optional[_ReplicationSnapshot] = None
        if io_vals or sql_vals or lag_vals:
            replication = _ReplicationSnapshot(
                io_running=min(io_vals) if io_vals else 1.0,
                sql_running=min(sql_vals) if sql_vals else 1.0,
                lag_s=max(lag_vals) if lag_vals else None,
            )

        diag: Dict[str, str] = {}
        if mysql_version:
            diag["mysql_version"] = mysql_version
        if not is_up:
            diag["last_error"] = "mysqld_exporter 报告 mysql_up=0"
        self._diagnostics[asset_key] = diag

        return _compute_mysql_metrics(
            cache=self._prev,
            asset_key=asset_key,
            ts=ts,
            up=is_up,
            threads_connected=threads_connected,
            max_connections=max_connections,
            threads_running=threads_running,
            questions=questions if questions is not None else queries_fallback,
            transactions=transactions,
            slow_queries=slow_queries,
            bp_read_requests=bp_read_requests,
            bp_reads=bp_reads,
            replication=replication,
            row_lock_current_waits=row_lock_waits,
            row_lock_time_avg_ms=row_lock_avg_ms,
            deadlocks=deadlocks,
        )

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = (
            db.query(Asset)
            .filter(Asset.collector_type == "mysqld_exporter", Asset.target != "")
            .all()
        )
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        sem = asyncio.Semaphore(16)
        async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
            async def _scrape_one(asset: Asset) -> Tuple[Asset, Optional[str], Optional[str]]:
                scrape_url = self._scrape_urls.get(asset.asset_key) or asset.target
                async with sem:
                    try:
                        resp = await client.get(scrape_url)
                        resp.raise_for_status()
                        return asset, resp.text, None
                    except Exception as exc:
                        safe_err = sanitize_url_secrets(str(exc))[:300]
                        logger.warning(
                            "[Humon] mysqld_exporter scrape failed for %s: %s",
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
                            metric_name="db.up",
                            value=0.0,
                            unit="",
                            collected_at=now,
                        )
                    )

        written = store.write_batch(db, records)
        db.commit()
        return written
