from __future__ import annotations

import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient

from app.collectors.node_exporter import NodeExporterCollector
from app.config import Settings
from app.main import create_app
from app.models import Asset, MetricSample, utcnow
from app.services.watchdog import check_agent_heartbeats

NODE_EXPORTER_SAMPLE_T1 = """
# HELP node_cpu_seconds_total Seconds the CPUs spent in each mode.
node_cpu_seconds_total{cpu="0",mode="idle"} 1000.0
node_cpu_seconds_total{cpu="0",mode="user"} 200.0
node_cpu_seconds_total{cpu="0",mode="system"} 100.0
node_memory_MemTotal_bytes 1000000000
node_memory_MemAvailable_bytes 250000000
node_filesystem_size_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 100000000000
node_filesystem_avail_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 40000000000
node_filesystem_size_bytes{device="tmpfs",fstype="tmpfs",mountpoint="/run"} 500000000
node_filesystem_avail_bytes{device="tmpfs",fstype="tmpfs",mountpoint="/run"} 100000000
node_network_receive_bytes_total{device="lo"} 9999999
node_network_receive_bytes_total{device="eth0"} 100000
node_network_transmit_bytes_total{device="eth0"} 50000
node_load1 1.42
"""

NODE_EXPORTER_SAMPLE_T2 = """
node_cpu_seconds_total{cpu="0",mode="idle"} 1012.0
node_cpu_seconds_total{cpu="0",mode="user"} 206.0
node_cpu_seconds_total{cpu="0",mode="system"} 102.0
node_memory_MemTotal_bytes 1000000000
node_memory_MemAvailable_bytes 250000000
node_filesystem_size_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 100000000000
node_filesystem_avail_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 40000000000
node_network_receive_bytes_total{device="lo"} 99999999
node_network_receive_bytes_total{device="eth0"} 225000
node_network_transmit_bytes_total{device="eth0"} 100000
node_load1 1.85
"""


def _login_headers(client: TestClient) -> dict:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_agent_push_ingest_autoregister_and_watchdog(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'ingest.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="super-agent-token",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        # 1. 非法 Agent Token 被拒绝
        bad = client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer wrong-token"},
            json={"asset_key": "edge-01", "metrics": []},
        )
        assert bad.status_code == 401

        # 2. 合法上报自动注册环境与资产
        payload = {
            "asset_key": "agent-node-01",
            "name": "app-01",
            "env": "prod",
            "category": "infra",
            "asset_type": "host",
            "target": "10.0.0.15",
            "labels": {"role": "api", "zone": "az-a"},
            "interval_seconds": 15,
            "metrics": [
                {"name": "infra.cpu.usage_pct", "value": 42.5, "unit": "%"},
                {"name": "infra.mem.usage_pct", "value": 63.0, "unit": "%"},
                {"name": "infra.disk.usage_pct", "value": 51.2, "unit": "%"},
            ],
        }
        ok = client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer super-agent-token"},
            json=payload,
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["asset_key"] == "agent-node-01"
        assert body["accepted_metrics"] == 4  # 3 metrics + auto infra.node.up

        # 3. 面板查询可见该自动注册资产与标签
        headers = _login_headers(client)
        assets = client.get("/api/assets?env=prod&label=role=api", headers=headers).json()
        assert len(assets) == 1
        assert assets[0]["collector_type"] == "humon_agent"
        assert assets[0]["metrics"]["infra.cpu.usage_pct"]["value"] == 42.5

        detail = client.get(f"/api/assets/{assets[0]['id']}?range=1h", headers=headers).json()
        assert "infra.cpu.usage_pct" in detail["series"]

        # 4. 模拟心跳超时，看门狗自动判定离线
        with app.state.session_factory() as db:
            asset = db.query(Asset).filter(Asset.asset_key == "agent-node-01").first()
            assert asset is not None
            asset.last_seen_at = utcnow() - dt.timedelta(seconds=120)
            db.commit()

            down_keys = check_agent_heartbeats(db, app.state.metric_store)
            assert down_keys == ["agent-node-01"]
            db.refresh(asset)
            assert asset.status == "down"


def test_node_exporter_parser_and_counter_deltas() -> None:
    collector = NodeExporterCollector()
    t1 = dt.datetime(2026, 12, 28, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 28, 8, 0, 10)

    first = dict((name, val) for name, val, _ in collector.extract_metrics("host-1", NODE_EXPORTER_SAMPLE_T1, t1))
    assert first["infra.node.up"] == 1.0
    assert first["infra.mem.usage_pct"] == 75.0
    assert first["infra.disk.usage_pct"] == 60.0
    assert first["infra.load.1m"] == 1.42
    assert "infra.cpu.usage_pct" not in first  # 首轮无前值不伪造 CPU

    second = dict((name, val) for name, val, _ in collector.extract_metrics("host-1", NODE_EXPORTER_SAMPLE_T2, t2))
    # delta_idle = 12, delta_total = 20 => cpu = (1 - 12/20)*100 = 40.0%
    assert second["infra.cpu.usage_pct"] == 40.0
    # eth0 rx delta = 125000 bytes / 10s * 8 / 1000 = 100.0 kbps (lo ignored)
    assert second["infra.net.rx_kbps"] == 100.0
    # eth0 tx delta = 50000 bytes / 10s * 8 / 1000 = 40.0 kbps
    assert second["infra.net.tx_kbps"] == 40.0


def test_node_exporter_multidisk_system_and_data_mounts() -> None:
    gib = 1024 ** 3
    sample = f"""
node_filesystem_size_bytes{{device="/dev/vda1",fstype="ext4",mountpoint="/"}} {100 * gib}
node_filesystem_avail_bytes{{device="/dev/vda1",fstype="ext4",mountpoint="/"}} {60 * gib}
node_filesystem_size_bytes{{device="/dev/vda1",fstype="ext4",mountpoint="/var/bind-dup"}} {100 * gib}
node_filesystem_avail_bytes{{device="/dev/vda1",fstype="ext4",mountpoint="/var/bind-dup"}} {60 * gib}
node_filesystem_size_bytes{{device="/dev/vdb1",fstype="xfs",mountpoint="/data"}} {500 * gib}
node_filesystem_avail_bytes{{device="/dev/vdb1",fstype="xfs",mountpoint="/data"}} {60 * gib}
node_filesystem_size_bytes{{device="/dev/vda2",fstype="ext4",mountpoint="/boot"}} {1 * gib}
node_filesystem_avail_bytes{{device="/dev/vda2",fstype="ext4",mountpoint="/boot"}} {0}
node_filesystem_size_bytes{{device="tmpfs",fstype="tmpfs",mountpoint="/run"}} {2 * gib}
node_filesystem_avail_bytes{{device="tmpfs",fstype="tmpfs",mountpoint="/run"}} {1 * gib}
"""
    collector = NodeExporterCollector()
    metrics = dict((name, val) for name, val, _ in collector.extract_metrics("multi-disk-host", sample))

    assert metrics["infra.disk.usage_pct[/]"] == 40.0
    assert metrics["infra.disk.used_gb[/]"] == 40.0
    assert metrics["infra.disk.total_gb[/]"] == 100.0
    assert metrics["infra.disk.usage_pct[/data]"] == 88.0
    assert metrics["infra.disk.used_gb[/data]"] == 440.0
    assert metrics["infra.disk.total_gb[/data]"] == 500.0
    # 聚合指标取所有真实分区最高值（数据盘 88% > 系统盘 40%）
    assert metrics["infra.disk.usage_pct"] == 88.0
    # 虚拟挂载、/boot 及同一块设备的 bind mount 去重
    assert "infra.disk.usage_pct[/boot]" not in metrics
    assert "infra.disk.usage_pct[/run]" not in metrics
    assert "infra.disk.usage_pct[/var/bind-dup]" not in metrics


def test_mock_overview_anomaly_injection_and_prune(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'mock.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        collector_mode="mock",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        headers = _login_headers(client)
        overview = client.get("/api/overview?env=prod&range=1h", headers=headers)
        assert overview.status_code == 200
        data = overview.json()
        assert data["total_assets"] >= 5
        assert len(data["trends"]["infra"]) > 0

        # 注入高 CPU 异常并验证状态变 critical
        sim = client.post(
            "/api/dev/simulate-anomaly",
            headers=headers,
            json={
                "asset_key": "mock-prod-web-01",
                "metric_name": "infra.cpu.usage_pct",
                "value": 96.5,
                "duration_seconds": 60,
            },
        )
        assert sim.status_code == 200
        assets = client.get("/api/assets?env=prod&q=web-01", headers=headers).json()
        assert assets[0]["status"] == "critical"
        assert assets[0]["metrics"]["infra.cpu.usage_pct"]["value"] == 96.5

    # 验证过期清理
    with app.state.session_factory() as db:
        old_sample = MetricSample(
            asset_id=assets[0]["id"],
            metric_name="infra.cpu.usage_pct",
            value=10.0,
            unit="%",
            collected_at=utcnow() - dt.timedelta(days=10),
        )
        db.add(old_sample)
        db.commit()
        deleted = app.state.metric_store.prune_older_than(db, utcnow() - dt.timedelta(days=7))
        assert deleted >= 1
