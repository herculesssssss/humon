from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path
from typing import List, Tuple

import httpx
from fastapi.testclient import TestClient

from app.collectors.mock import derive_asset_status
from app.collectors.node_exporter import NodeExporterCollector
from app.collectors.probe import ProbeCollector, ProbeTargetConfig, SpringActuatorCollector
from app.collectors.redis_collector import RedisCollector, parse_redis_info_text
from app.config import Settings
from app.main import create_app
from app.models import AlertEvent, MetricSample, utcnow
from app.services.wecom import AlertNotificationItem, WeComNotifier

ACTUATOR_T1 = """
jvm_memory_used_bytes{area="heap",id="G1 Eden Space"} 400000000
jvm_memory_used_bytes{area="heap",id="G1 Old Gen"} 300000000
jvm_memory_max_bytes{area="heap",id="G1 Eden Space"} 500000000
jvm_memory_max_bytes{area="heap",id="G1 Old Gen"} 500000000
jvm_threads_live_threads 48
jvm_gc_pause_seconds_count{action="end of minor GC"} 10
jvm_gc_pause_seconds_sum{action="end of minor GC"} 0.200
jvm_gc_pause_seconds_max{action="end of minor GC"} 0.035
http_server_requests_seconds_count{status="200",uri="/api/orders"} 1000
http_server_requests_seconds_count{status="500",uri="/api/orders"} 10
http_server_requests_seconds_sum{status="200",uri="/api/orders"} 50.0
http_server_requests_seconds_sum{status="500",uri="/api/orders"} 2.0
http_server_requests_seconds_max{status="200",uri="/api/orders"} 0.120
"""

ACTUATOR_T2 = """
jvm_memory_used_bytes{area="heap",id="G1 Eden Space"} 450000000
jvm_memory_used_bytes{area="heap",id="G1 Old Gen"} 400000000
jvm_memory_max_bytes{area="heap",id="G1 Eden Space"} 500000000
jvm_memory_max_bytes{area="heap",id="G1 Old Gen"} 500000000
jvm_threads_live_threads 62
jvm_gc_pause_seconds_count{action="end of minor GC"} 12
jvm_gc_pause_seconds_sum{action="end of minor GC"} 0.280
jvm_gc_pause_seconds_max{action="end of minor GC"} 0.045
http_server_requests_seconds_count{status="200",uri="/api/orders"} 1190
http_server_requests_seconds_count{status="500",uri="/api/orders"} 20
http_server_requests_seconds_sum{status="200",uri="/api/orders"} 60.0
http_server_requests_seconds_sum{status="500",uri="/api/orders"} 4.0
http_server_requests_seconds_max{status="200",uri="/api/orders"} 0.180
"""


def _login_headers(client: TestClient) -> dict:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_redis_collector_metrics_and_replica() -> None:
    collector = RedisCollector()
    t1 = dt.datetime(2026, 12, 30, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 30, 8, 0, 10)

    info1 = parse_redis_info_text(
        """
# Server
redis_version:7.2.4
# Clients
connected_clients:120
maxclients:1000
blocked_clients:1
# Memory
used_memory:536870912
maxmemory:1073741824
mem_fragmentation_ratio:1.15
# Stats
total_commands_processed:10000
instantaneous_ops_per_sec:850
keyspace_hits:9000
keyspace_misses:1000
# Replication
role:master
"""
    )
    m1 = dict((k, v) for k, v, _ in collector.extract_from_info("redis-1", info1, collected_at=t1))
    assert m1["db.up"] == 1.0
    assert m1["db.connections.active"] == 120.0
    assert m1["db.connections.usage_pct"] == 12.0
    assert m1["db.mem.usage_pct"] == 50.0
    assert m1["db.mem.frag_ratio"] == 1.15
    assert m1["db.cache.hit_pct"] == 90.0
    assert m1["db.qps"] == 850.0
    assert "db.replication.io_running" not in m1
    assert derive_asset_status("db", m1) == "healthy"
    assert collector.get_diagnostics("redis-1")["redis_version"] == "7.2.4"

    # 从库主从链路断开
    info2 = parse_redis_info_text(
        """
redis_version:7.2.4
connected_clients:200
maxclients:1000
blocked_clients:6
used_memory:966367641
maxmemory:1073741824
mem_fragmentation_ratio:1.42
total_commands_processed:15000
keyspace_hits:9800
keyspace_misses:1200
role:slave
master_host:10.0.0.24
master_port:6379
master_link_status:down
master_link_down_since_seconds:45
master_last_io_seconds_ago:45
"""
    )
    m2 = dict((k, v) for k, v, _ in collector.extract_from_info("redis-1", info2, collected_at=t2))
    assert m2["db.qps"] == 500.0
    assert m2["db.cache.hit_pct"] == 80.0
    assert m2["db.replication.io_running"] == 0.0
    assert m2["db.replication.lag_s"] == 45.0
    assert derive_asset_status("db", m2) == "critical"
    assert collector.get_diagnostics("redis-1")["source_host"] == "10.0.0.24:6379"
    assert "45s" in collector.get_diagnostics("redis-1")["replication_error"]


def test_spring_actuator_jvm_and_http_metrics() -> None:
    collector = SpringActuatorCollector()
    t1 = dt.datetime(2026, 12, 30, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 30, 8, 0, 10)

    m1 = dict((k, v) for k, v, _ in collector.extract_metrics("order-java", ACTUATOR_T1, t1))
    assert m1["http.up"] == 1.0
    assert m1["jvm.heap.usage_pct"] == 70.0
    assert m1["jvm.threads.live"] == 48.0
    assert m1["http.latency.p95_ms"] == 120.0

    m2 = dict((k, v) for k, v, _ in collector.extract_metrics("order-java", ACTUATOR_T2, t2))
    assert m2["jvm.heap.usage_pct"] == 85.0
    assert m2["jvm.threads.live"] == 62.0
    # delta gc: 0.080s / 2 = 40.0 ms
    assert m2["jvm.gc.pause_ms"] == 40.0
    # delta req = 200 / 10s = 20.0/s; delta err = 10 / 200 = 5.0%
    assert m2["http.req.rate"] == 20.0
    assert m2["http.error.rate_pct"] == 5.0
    assert m2["http.latency.p95_ms"] == 180.0
    assert derive_asset_status("service", m2) == "critical"


def test_node_exporter_inode_and_disk_io() -> None:
    collector = NodeExporterCollector()
    t1 = dt.datetime(2026, 12, 30, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 30, 8, 0, 10)
    s1 = """
node_filesystem_size_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 107374182400
node_filesystem_avail_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 53687091200
node_filesystem_files{device="/dev/vda1",fstype="ext4",mountpoint="/"} 1000000
node_filesystem_files_free{device="/dev/vda1",fstype="ext4",mountpoint="/"} 150000
node_disk_io_time_seconds_total{device="vda"} 100.0
node_disk_reads_completed_total{device="vda"} 2000
node_disk_writes_completed_total{device="vda"} 3000
"""
    s2 = """
node_filesystem_size_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 107374182400
node_filesystem_avail_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 53687091200
node_filesystem_files{device="/dev/vda1",fstype="ext4",mountpoint="/"} 1000000
node_filesystem_files_free{device="/dev/vda1",fstype="ext4",mountpoint="/"} 150000
node_disk_io_time_seconds_total{device="vda"} 104.5
node_disk_reads_completed_total{device="vda"} 2600
node_disk_writes_completed_total{device="vda"} 3400
"""
    m1 = dict((k, v) for k, v, _ in collector.extract_metrics("host-io", s1, t1))
    assert m1["infra.disk.inode_pct[/]"] == 85.0
    assert m1["infra.disk.inode_pct"] == 85.0

    m2 = dict((k, v) for k, v, _ in collector.extract_metrics("host-io", s2, t2))
    # io_time delta 4.5s / 10s = 45.0%; ops delta 1000 / 10s = 100.0/s
    assert m2["infra.disk.io_util_pct"] == 45.0
    assert m2["infra.disk.iops"] == 100.0
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.proc.up": 0.0}) == "critical"
    # 默认阈值：CPU 70/85，内存与磁盘 80/90
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.cpu.usage_pct": 69.9}) == "healthy"
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.cpu.usage_pct": 70.0}) == "warning"
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.cpu.usage_pct": 85.0}) == "critical"
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.mem.usage_pct": 80.0}) == "warning"
    assert derive_asset_status("infra", {"infra.node.up": 1.0, "infra.disk.usage_pct": 80.0}) == "warning"


def test_probe_collector_and_config_hot_reload(tmp_path: Path, monkeypatch) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
environments:
  - code: prod
    name: Production
    region: az-1
assets:
  - asset_key: prod-api-health
    env: prod
    category: service
    asset_type: http
    name: api-health
    collector_type: http_probe
    target: https://api.example.com/health
""",
        encoding="utf-8",
    )
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'reload.db'}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    # 验证 SSL 到期天数状态判定
    assert derive_asset_status("service", {"http.up": 1.0, "http.ssl.expiry_days": 5.0}) == "critical"
    assert derive_asset_status("service", {"http.up": 1.0, "http.ssl.expiry_days": 12.0}) == "warning"

    # 验证 ProbeCollector 滚动窗口错误率与延迟计算
    prober = ProbeCollector(window_size=10)
    m_ok = dict((k, v) for k, v, _ in prober._record_window_metrics("svc-1", True, 42.0))
    m_fail = dict((k, v) for k, v, _ in prober._record_window_metrics("svc-1", False, 180.0))
    assert m_ok["http.up"] == 1.0
    assert m_fail["http.up"] == 0.0
    assert m_fail["http.error.rate_pct"] == 50.0
    assert m_fail["http.latency.p95_ms"] == 180.0

    # 验证配置热重载：新增一个 Redis 目标后无需重启即可同步入库并刷新采集器
    with TestClient(app) as client:
        headers = _login_headers(client)
        cfg_file.write_text(
            """
environments:
  - code: prod
    name: Production
    region: az-1
assets:
  - asset_key: prod-api-health
    env: prod
    category: service
    asset_type: http
    name: api-health
    collector_type: http_probe
    target: https://api.example.com/health
  - asset_key: prod-redis-01
    env: prod
    category: db
    asset_type: redis
    name: redis-01
    collector_type: redis
    target: redis://:secret123@10.0.0.24:6379
""",
            encoding="utf-8",
        )
        reloaded = client.post("/api/system/reload", headers=headers)
        assert reloaded.status_code == 200
        assert reloaded.json()["stats"]["assets"] == 2

        db_assets = client.get("/api/assets?env=prod&category=db", headers=headers).json()
        assert len(db_assets) == 1
        assert db_assets[0]["target"] == "10.0.0.24:6379"
        assert "secret123" not in str(db_assets[0])
        assert "prod-redis-01" in app.state.redis_collector._configs

        # 非法 YAML 返回 400 且不破坏已有资产
        cfg_file.write_text("assets: [unclosed", encoding="utf-8")
        bad = client.post("/api/system/reload", headers=headers)
        assert bad.status_code == 400
        still_there = client.get("/api/assets?env=prod&category=db", headers=headers).json()
        assert len(still_there) == 1


def test_maintenance_window_and_multichannel_notifiers(tmp_path: Path) -> None:
    sent_requests: List[Tuple[str, dict]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        sent_requests.append((str(request.url), json.loads(request.content.decode("utf-8"))))
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok", "code": 0})

    notifier = WeComNotifier(transport=httpx.MockTransport(_handler))

    # 1. 验证钉钉 / 飞书 / 通用 Webhook 推送格式
    sample_item = AlertNotificationItem(
        event_id=1,
        event_type="firing",
        severity="critical",
        env_code="prod",
        asset_id=1,
        asset_name="order-service",
        asset_target="10.0.0.35:8080",
        rule_name="High JVM Heap",
        metric_name="jvm.heap.usage_pct",
        operator=">",
        value=92.4,
        threshold=85.0,
        labels={"runtime": "java"},
        occurred_at=utcnow(),
    )
    ok_dt, _ = asyncio.run(
        notifier.send_alert("dingtalk", "https://oapi.dingtalk.com/robot/send?access_token=abc", [sample_item], "http://localhost:5173")
    )
    ok_fs, _ = asyncio.run(
        notifier.send_alert("feishu", "https://open.feishu.cn/open-apis/bot/v2/hook/xyz", [sample_item], "http://localhost:5173")
    )
    ok_wh, _ = asyncio.run(
        notifier.send_alert("webhook", "https://hooks.example.com/alerts", [sample_item], "http://localhost:5173")
    )
    assert ok_dt and ok_fs and ok_wh
    assert sent_requests[0][1]["msgtype"] == "markdown"
    assert sent_requests[1][1]["msg_type"] == "interactive"
    assert sent_requests[2][1]["source"] == "humon"
    assert sent_requests[2][1]["items"][0]["metric_name"] == "jvm.heap.usage_pct"

    # 2. 验证发版维护窗口抑制告警推送
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'maint.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        collector_mode="mock",
    )
    app = create_app(settings=settings, enable_scheduler=False, wecom_notifier=notifier)

    with TestClient(app) as client:
        headers = _login_headers(client)
        # 创建钉钉渠道
        ch_resp = client.post(
            "/api/alerts/channels",
            headers=headers,
            json={
                "name": "Prod DingTalk",
                "channel_type": "dingtalk",
                "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=1234567890abcdef",
                "is_enabled": True,
            },
        )
        assert ch_resp.status_code == 201
        assert "1234****cdef" in ch_resp.json()["webhook_preview"]

        # 为 prod 环境开启 60 分钟发版维护窗口
        mw_resp = client.post(
            "/api/alerts/maintenance",
            headers=headers,
            json={
                "name": "Prod Release Window",
                "selector": {"env": "prod"},
                "duration_minutes": 60,
                "reason": "v2.5 deployment",
            },
        )
        assert mw_resp.status_code == 201
        mw_id = mw_resp.json()["id"]

        # 注入 prod web-01 高 CPU 两次触发规则，应被维护窗口抑制不推送
        sent_before = len(sent_requests)
        for _ in range(2):
            client.post(
                "/api/dev/simulate-anomaly",
                headers=headers,
                json={
                    "asset_key": "mock-prod-web-01",
                    "metric_name": "infra.cpu.usage_pct",
                    "value": 96.0,
                    "duration_seconds": 120,
                },
            )
        with app.state.session_factory() as db:
            asyncio.run(app.state.alert_engine.flush_due_batches(db, force=True))
            ev = (
                db.query(AlertEvent)
                .filter(AlertEvent.event_type == "firing", AlertEvent.asset_name == "web-01")
                .order_by(AlertEvent.id.desc())
                .first()
            )
            assert ev is not None
            assert ev.notify_status == "skipped"
            assert "maintenance: Prod Release Window" in ev.notify_error
        assert len(sent_requests) == sent_before

        # 提前结束维护窗口
        del_resp = client.delete(f"/api/alerts/maintenance/{mw_id}", headers=headers)
        assert del_resp.status_code == 200
        remaining = client.get("/api/alerts/maintenance", headers=headers).json()
        assert remaining == []


def test_status_thresholds_config_hot_reload(tmp_path: Path) -> None:
    """验证 status_thresholds 默认值（70/80/85/90）、config.yaml 热重载即时重算与参数校验。"""
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("collector:\n  mode: real\n", encoding="utf-8")

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'thresholds.db'}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-thresholds-32-chars!!",
        admin_username="admin",
        admin_password="test-password",
        agent_token="test-agent-token",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        # 1. 默认阈值应为开源默认值 CPU 70/85、Mem & Disk 80/90
        health_default = client.get("/api/health").json()["status_thresholds"]
        assert health_default == {
            "infra_cpu_warning": 70.0,
            "infra_cpu_critical": 85.0,
            "infra_mem_warning": 80.0,
            "infra_mem_critical": 90.0,
            "infra_disk_warning": 80.0,
            "infra_disk_critical": 90.0,
        }

        token = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "test-password"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 2. 上报一台内存 84% 的主机：默认阈值下应为 warning
        push = client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer test-agent-token"},
            json={
                "asset_key": "node-mem-84",
                "env": "prod",
                "category": "infra",
                "asset_type": "host",
                "name": "node-mem-84",
                "target": "10.0.0.84",
                "metrics": [
                    {"name": "infra.node.up", "value": 1.0},
                    {"name": "infra.cpu.usage_pct", "value": 15.0, "unit": "%"},
                    {"name": "infra.mem.usage_pct", "value": 84.0, "unit": "%"},
                    {"name": "infra.disk.usage_pct", "value": 82.0, "unit": "%"},
                ],
            },
        )
        assert push.status_code == 200
        assets = client.get("/api/assets?env=prod", headers=headers).json()
        assert assets[0]["status"] == "warning"

        # 3. 修改 config.yaml 将 CPU/内存/磁盘全部调为 90% 并热重载 -> 现有主机立刻转为 healthy
        cfg_file.write_text(
            """
collector:
  mode: real
status_thresholds:
  infra_cpu_warning: 90
  infra_cpu_critical: 90
  infra_mem_warning: 90
  infra_mem_critical: 90
  infra_disk_warning: 90
  infra_disk_critical: 90
""",
            encoding="utf-8",
        )
        reload_resp = client.post("/api/system/reload", headers=headers)
        assert reload_resp.status_code == 200
        assert reload_resp.json()["status_thresholds"]["infra_mem_warning"] == 90.0
        assert client.get("/api/health").json()["status_thresholds"]["infra_cpu_critical"] == 90.0
        assets_after = client.get("/api/assets?env=prod", headers=headers).json()
        assert assets_after[0]["status"] == "healthy"

        # 4. 非法阈值（warning > critical）应拒绝并返回 400
        cfg_file.write_text(
            """
status_thresholds:
  infra_cpu_warning: 95
  infra_cpu_critical: 85
""",
            encoding="utf-8",
        )
        bad_resp = client.post("/api/system/reload", headers=headers)
        assert bad_resp.status_code == 400

        # 5. 移除 status_thresholds 后热重载应恢复默认 70/80/85/90，且主机重新回到 warning
        cfg_file.write_text("collector:\n  mode: real\n", encoding="utf-8")
        reset_resp = client.post("/api/system/reload", headers=headers)
        assert reset_resp.status_code == 200
        assert reset_resp.json()["status_thresholds"]["infra_cpu_warning"] == 70.0
        assert reset_resp.json()["status_thresholds"]["infra_cpu_critical"] == 85.0
        assets_reset = client.get("/api/assets?env=prod", headers=headers).json()
        assert assets_reset[0]["status"] == "warning"
