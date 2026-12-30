from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import socket
import ssl
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlsplit

from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.models import Asset, utcnow
from app.store.base import MetricRecord, MetricStore

logger = logging.getLogger("humon.redis")


@dataclass
class RedisTargetConfig:
    host: str
    port: int = 6379
    username: str = ""
    password: str = ""
    connect_timeout: float = 5.0
    ssl: bool = False


@dataclass
class _RedisCounterSnapshot:
    ts: dt.datetime
    total_commands: Optional[float]
    keyspace_hits: Optional[float]
    keyspace_misses: Optional[float]


def _encode_resp_command(*parts: str) -> bytes:
    chunks = [f"*{len(parts)}\r\n".encode("utf-8")]
    for p in parts:
        raw = p.encode("utf-8")
        chunks.append(f"${len(raw)}\r\n".encode("utf-8"))
        chunks.append(raw + b"\r\n")
    return b"".join(chunks)


_MAX_RESP_BULK_BYTES = 16 * 1024 * 1024
_MAX_RESP_ARRAY_LEN = 10_000
_MAX_RESP_DEPTH = 8


def _read_exact(fp: Any, length: int) -> bytes:
    buf = bytearray()
    remaining = length
    while remaining > 0:
        chunk = fp.read(remaining)
        if not chunk:
            raise ConnectionError("Redis connection closed before bulk payload completed")
        buf.extend(chunk)
        remaining -= len(chunk)
    return bytes(buf)


def _read_resp_reply(fp: Any, depth: int = 0) -> Any:
    if depth > _MAX_RESP_DEPTH:
        raise RuntimeError("Redis RESP nesting depth exceeded")
    prefix = fp.read(1)
    if not prefix:
        raise ConnectionError("Redis connection closed unexpectedly")
    line = fp.readline()
    text = line.rstrip(b"\r\n").decode("utf-8", errors="replace")
    if prefix == b"+":
        return text
    if prefix == b"-":
        raise RuntimeError(f"Redis error: {text}")
    if prefix == b":":
        return int(text)
    if prefix == b"$":
        length = int(text)
        if length < 0:
            return None
        if length > _MAX_RESP_BULK_BYTES:
            raise RuntimeError(f"Redis bulk reply too large: {length} bytes")
        data = _read_exact(fp, length)
        _read_exact(fp, 2)  # trailing \r\n
        return data.decode("utf-8", errors="replace")
    if prefix == b"*":
        count = int(text)
        if count < 0:
            return None
        if count > _MAX_RESP_ARRAY_LEN:
            raise RuntimeError(f"Redis array reply too large: {count} items")
        return [_read_resp_reply(fp, depth + 1) for _ in range(count)]
    raise RuntimeError(f"Unexpected Redis RESP prefix: {prefix!r}")


def parse_redis_info_text(text: str) -> Dict[str, str]:
    """解析 Redis INFO 返回的 key:value 文本。"""
    out: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip().lower()] = v.strip()
    return out


def _to_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return None if num != num else num


def _parse_redis_target_config(item: Dict[str, Any]) -> Optional[RedisTargetConfig]:
    raw_target = str(item.get("target") or "").strip()
    redis_cfg = item.get("redis") if isinstance(item.get("redis"), dict) else {}

    host = ""
    port = 6379
    username = ""
    password = ""
    use_ssl = False

    if raw_target:
        if "://" in raw_target:
            parsed = urlsplit(raw_target)
            use_ssl = parsed.scheme.lower() == "rediss"
            host = parsed.hostname or ""
            port = parsed.port or 6379
            username = unquote(parsed.username or "")
            password = unquote(parsed.password or "")
        elif ":" in raw_target:
            h, p = raw_target.rsplit(":", 1)
            host = h.strip()
            try:
                port = int(p.strip())
            except ValueError:
                port = 6379
        else:
            host = raw_target

    if redis_cfg.get("host"):
        host = str(redis_cfg["host"]).strip()
    if redis_cfg.get("port") is not None:
        port = int(redis_cfg["port"])
    if redis_cfg.get("username"):
        username = str(redis_cfg["username"]).strip()
    if redis_cfg.get("password"):
        password = str(redis_cfg["password"])
    elif redis_cfg.get("password_env"):
        password = os.getenv(str(redis_cfg["password_env"]).strip(), "")
    if "ssl" in redis_cfg:
        use_ssl = bool(redis_cfg["ssl"])

    if not host:
        return None

    return RedisTargetConfig(
        host=host,
        port=port,
        username=username,
        password=password,
        connect_timeout=float(redis_cfg.get("connect_timeout", 5.0)),
        ssl=use_ssl,
    )


def _parse_redis_configs(yaml_data: Dict[str, Any]) -> Dict[str, RedisTargetConfig]:
    configs: Dict[str, RedisTargetConfig] = {}
    assets_cfg = yaml_data.get("assets") if isinstance(yaml_data, dict) else None
    if not isinstance(assets_cfg, list):
        return configs
    for item in assets_cfg:
        if not isinstance(item, dict):
            continue
        if str(item.get("collector_type", "")).strip() != "redis":
            continue
        asset_key = str(item.get("asset_key", "")).strip()
        if not asset_key:
            continue
        cfg = _parse_redis_target_config(item)
        if cfg is not None:
            configs[asset_key] = cfg
    return configs


class RedisCollector:
    """直连 Redis 零依赖只读采集器（纯标准库 RESP 协议）：支持内存、碎片率、命中率、QPS、连接与主从监控。"""

    def __init__(self, target_configs: Optional[Dict[str, RedisTargetConfig]] = None) -> None:
        self._configs: Dict[str, RedisTargetConfig] = dict(target_configs or {})
        self._prev: Dict[str, _RedisCounterSnapshot] = {}
        self._diagnostics: Dict[str, Dict[str, str]] = {}

    @classmethod
    def from_yaml(cls, yaml_data: Dict[str, Any]) -> "RedisCollector":
        return cls(target_configs=_parse_redis_configs(yaml_data))

    def reload_from_yaml(self, yaml_data: Dict[str, Any]) -> None:
        self._configs = _parse_redis_configs(yaml_data)
        valid = set(self._configs.keys())
        for k in list(self._prev.keys()):
            if k not in valid:
                self._prev.pop(k, None)
        for k in list(self._diagnostics.keys()):
            if k not in valid:
                self._diagnostics.pop(k, None)

    def evict_asset(self, asset_key: str) -> None:
        self._prev.pop(asset_key, None)
        self._diagnostics.pop(asset_key, None)

    def get_diagnostics(self, asset_key: str) -> Dict[str, str]:
        return dict(self._diagnostics.get(asset_key, {}))

    @staticmethod
    def _query_instance(cfg: RedisTargetConfig) -> Tuple[Dict[str, str], Optional[float]]:
        raw_sock = socket.create_connection((cfg.host, cfg.port), timeout=cfg.connect_timeout)
        sock: socket.socket = raw_sock
        fp: Any = None
        try:
            if cfg.ssl:
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw_sock, server_hostname=cfg.host)
            sock.settimeout(cfg.connect_timeout)
            fp = sock.makefile("rb")
            if cfg.password:
                if cfg.username:
                    sock.sendall(_encode_resp_command("AUTH", cfg.username, cfg.password))
                else:
                    sock.sendall(_encode_resp_command("AUTH", cfg.password))
                _read_resp_reply(fp)

            sock.sendall(_encode_resp_command("INFO"))
            info_raw = _read_resp_reply(fp)
            info_map = parse_redis_info_text(str(info_raw or ""))

            maxclients = _to_float(info_map.get("maxclients"))
            if maxclients is None:
                try:
                    sock.sendall(_encode_resp_command("CONFIG", "GET", "maxclients"))
                    cfg_reply = _read_resp_reply(fp)
                    if isinstance(cfg_reply, list) and len(cfg_reply) >= 2:
                        maxclients = _to_float(cfg_reply[1])
                except Exception:
                    pass
            return info_map, maxclients
        finally:
            if fp is not None:
                try:
                    fp.close()
                except Exception:
                    pass
            try:
                sock.close()
            except Exception:
                pass
            if sock is not raw_sock:
                try:
                    raw_sock.close()
                except Exception:
                    pass

    def extract_from_info(
        self,
        asset_key: str,
        info_map: Dict[str, str],
        maxclients_override: Optional[float] = None,
        collected_at: Optional[dt.datetime] = None,
    ) -> List[Tuple[str, float, str]]:
        ts = collected_at or utcnow()
        m = {k.lower(): v for k, v in info_map.items()}

        results: List[Tuple[str, float, str]] = [("db.up", 1.0, "")]
        connected = _to_float(m.get("connected_clients"))
        maxclients = maxclients_override or _to_float(m.get("maxclients")) or 10000.0
        if connected is not None:
            results.append(("db.connections.active", round(connected, 2), ""))
            if maxclients > 0:
                usage_pct = max(0.0, min(100.0, (connected / maxclients) * 100.0))
                results.append(("db.connections.usage_pct", round(usage_pct, 2), "%"))

        blocked = _to_float(m.get("blocked_clients"))
        if blocked is not None:
            results.append(("db.blocked_clients", round(blocked, 2), ""))

        used_mem = _to_float(m.get("used_memory"))
        max_mem = _to_float(m.get("maxmemory"))
        if used_mem is not None and max_mem is not None and max_mem > 0:
            mem_pct = max(0.0, min(100.0, (used_mem / max_mem) * 100.0))
            results.append(("db.mem.usage_pct", round(mem_pct, 2), "%"))

        frag_ratio = _to_float(m.get("mem_fragmentation_ratio"))
        if frag_ratio is not None:
            results.append(("db.mem.frag_ratio", round(frag_ratio, 2), ""))

        total_cmds = _to_float(m.get("total_commands_processed"))
        hits = _to_float(m.get("keyspace_hits"))
        misses = _to_float(m.get("keyspace_misses"))
        inst_ops = _to_float(m.get("instantaneous_ops_per_sec"))

        prev = self._prev.get(asset_key)
        curr = _RedisCounterSnapshot(
            ts=ts, total_commands=total_cmds, keyspace_hits=hits, keyspace_misses=misses
        )
        self._prev[asset_key] = curr

        qps: Optional[float] = None
        if prev is not None:
            dt_sec = (curr.ts - prev.ts).total_seconds()
            if dt_sec > 0 and curr.total_commands is not None and prev.total_commands is not None:
                d_cmds = curr.total_commands - prev.total_commands
                if d_cmds >= 0:
                    qps = d_cmds / dt_sec
        if qps is None and inst_ops is not None:
            qps = inst_ops
        if qps is not None:
            results.append(("db.qps", round(qps, 2), "/s"))

        hit_pct: Optional[float] = None
        if (
            prev is not None
            and curr.keyspace_hits is not None
            and prev.keyspace_hits is not None
            and curr.keyspace_misses is not None
            and prev.keyspace_misses is not None
        ):
            dh = curr.keyspace_hits - prev.keyspace_hits
            dm = curr.keyspace_misses - prev.keyspace_misses
            if dh >= 0 and dm >= 0 and (dh + dm) > 0:
                hit_pct = (dh / (dh + dm)) * 100.0
        if hit_pct is None and hits is not None and misses is not None and (hits + misses) > 0:
            hit_pct = (hits / (hits + misses)) * 100.0
        if hit_pct is not None:
            results.append(("db.cache.hit_pct", round(max(0.0, min(100.0, hit_pct)), 2), "%"))

        diag: Dict[str, str] = {}
        if m.get("redis_version"):
            diag["redis_version"] = m["redis_version"]
        if m.get("role"):
            diag["role"] = m["role"]

        # 若为 Redis 从库，上报主从链路状态与最后同步间隔
        if m.get("role", "").lower() == "slave":
            link_up = 1.0 if m.get("master_link_status", "").lower() == "up" else 0.0
            results.append(("db.replication.io_running", link_up, ""))
            results.append(("db.replication.sql_running", link_up, ""))
            lag = _to_float(m.get("master_last_io_seconds_ago"))
            if lag is not None and lag >= 0:
                results.append(("db.replication.lag_s", round(lag, 2), "s"))
            master_host = m.get("master_host", "")
            master_port = m.get("master_port", "")
            if master_host:
                diag["source_host"] = f"{master_host}:{master_port}" if master_port else master_host
            if link_up < 1.0:
                down_s = m.get("master_link_down_since_seconds", "")
                diag["replication_error"] = (
                    f"Redis master link down ({down_s}s)" if down_s else "Redis master link down"
                )

        self._diagnostics[asset_key] = diag
        return results

    async def collect_once(self, db: Session, store: MetricStore) -> int:
        assets = db.query(Asset).filter(Asset.collector_type == "redis").all()
        if not assets:
            return 0

        now = utcnow()
        records: List[MetricRecord] = []
        sem = asyncio.Semaphore(16)

        async def _probe_one(
            asset: Asset,
        ) -> Tuple[Asset, Optional[Tuple[Dict[str, str], Optional[float]]], Optional[str]]:
            cfg = self._configs.get(asset.asset_key)
            if cfg is None and asset.target:
                cfg = _parse_redis_target_config({"target": asset.target})
            if cfg is None:
                return asset, None, "缺少 Redis 连接地址配置"
            async with sem:
                try:
                    data = await asyncio.to_thread(self._query_instance, cfg)
                    return asset, data, None
                except Exception as exc:
                    logger.warning("[Humon] Redis probe failed for %s: %s", asset.asset_key, exc)
                    return asset, None, str(exc)[:300]

        outcomes = await asyncio.gather(*(_probe_one(a) for a in assets))
        for asset, data, err_msg in outcomes:
            if data is not None:
                info_map, maxclients = data
                extracted = self.extract_from_info(
                    asset.asset_key,
                    info_map=info_map,
                    maxclients_override=maxclients,
                    collected_at=now,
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
