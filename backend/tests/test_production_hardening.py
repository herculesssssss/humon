from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.config import Settings
from app.db import create_db_engine, run_sqlite_maintenance
from app.main import create_app
from app.migrations import run_schema_migrations
from app.services.wecom import AlertNotificationItem, format_plain_markdown, format_wecom_markdown


def test_schema_migration_adds_agent_version_to_legacy_table(tmp_path):
    db_path = tmp_path / "legacy.db"
    engine = create_db_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE assets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset_key VARCHAR(128) NOT NULL,
                    name VARCHAR(128) NOT NULL
                )
                """
            )
        )

    applied = run_schema_migrations(engine)
    assert "001_add_asset_agent_version" in applied
    cols = {c["name"] for c in inspect(engine).get_columns("assets")}
    assert "agent_version" in cols

    # 二次执行幂等，不重复报错
    assert run_schema_migrations(engine) == []
    run_sqlite_maintenance(engine)
    engine.dispose()


def test_alert_formatting_uses_beijing_timezone():
    item = AlertNotificationItem(
        event_id=1,
        event_type="firing",
        severity="critical",
        env_code="prod",
        asset_id=7,
        asset_name="wy-charge",
        asset_target="10.1.60.15:8092",
        rule_name="High CPU",
        metric_name="infra.cpu.usage_pct",
        operator=">",
        value=92.5,
        threshold=85.0,
        labels={"env": "prod"},
        occurred_at=dt.datetime(2026, 12, 30, 4, 0, 0),  # 04:00 UTC == 12:00 CST
    )
    md = format_wecom_markdown([item], "https://humon.internal", timezone_name="Asia/Shanghai")
    assert "2026-12-30 12:00:00" in md
    assert "UTC" not in md

    _, plain = format_plain_markdown([item], "https://humon.internal", timezone_name="Asia/Shanghai")
    assert "2026-12-30 12:00:00" in plain


def test_security_guards_health_and_agent_version_lifecycle(tmp_path):
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>humon-spa</html>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'prod.db'}",
        collector_mode="real",
        jwt_secret="test-secret-key-for-hardening-suite-32b",
        admin_password="strong-password-123",
        agent_token="prod-agent-token",
        trust_proxy=False,
        max_ingest_bytes=2048,
        static_dir=str(static_dir),
    )
    app = create_app(settings=cfg, enable_scheduler=False)

    with TestClient(app) as client:
        # 1. 静态目录安全：/api/* 未命中返回 404 JSON，路径穿越被拦截
        api_404 = client.get("/api/nonexistent-endpoint")
        assert api_404.status_code == 404
        assert "humon-spa" not in api_404.text

        traversal = client.get("/%2e%2e/secret.txt")
        assert traversal.status_code in (400, 404)
        assert "top-secret" not in traversal.text

        # 2. 未开启 trust_proxy 时，伪造不同 X-Forwarded-For 仍会被同一来源 IP 限流
        for i in range(10):
            r = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong"},
                headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
            )
            assert r.status_code == 401
        blocked = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong"},
            headers={"X-Forwarded-For": "10.0.0.99"},
        )
        assert blocked.status_code == 429

        # 清空失败计数后正常登录
        app.state._login_fail_buckets.clear()
        login_resp = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "strong-password-123"},
        )
        assert login_resp.status_code == 200
        jwt_token = login_resp.json()["access_token"]
        auth_headers = {"Authorization": f"Bearer {jwt_token}"}

        # 3. Ingest 超过 max_ingest_bytes 返回 413
        oversized = {
            "asset_key": "prod-60-15",
            "env": "prod",
            "metrics": [{"name": f"m{i}", "value": 1.0, "unit": ""} for i in range(100)],
        }
        r413 = client.post(
            "/api/ingest",
            json=oversized,
            headers={"Authorization": "Bearer prod-agent-token"},
        )
        assert r413.status_code == 413

        # 4. Agent 上报版本号并在资产列表与详情中返回
        ok_push = client.post(
            "/api/ingest",
            json={
                "asset_key": "prod-60-15",
                "name": "prod-java-15",
                "env": "prod",
                "target": "10.1.60.15",
                "agent_version": "0.2.0",
                "metrics": [{"name": "infra.cpu.usage_pct", "value": 33.4, "unit": "%"}],
            },
            headers={"Authorization": "Bearer prod-agent-token"},
        )
        assert ok_push.status_code == 200

        assets_resp = client.get("/api/assets?category=infra", headers=auth_headers)
        assert assets_resp.status_code == 200
        items = assets_resp.json()
        assert len(items) == 1
        assert items[0]["agent_version"] == "0.2.0"

        detail_resp = client.get(f"/api/assets/{items[0]['id']}", headers=auth_headers)
        assert detail_resp.status_code == 200
        assert detail_resp.json()["agent_version"] == "0.2.0"

        # 5. 深度 /api/health：正常 200，调度器心跳超时时返回 503 unhealthy
        h_ok = client.get("/api/health")
        assert h_ok.status_code == 200
        assert h_ok.json()["db"]["ok"] is True
        assert h_ok.json()["timezone"] == "Asia/Shanghai"

        app.state.scheduler_state["enabled"] = True
        app.state.scheduler_state["last_tick_at"] = dt.datetime.now(dt.timezone.utc).replace(
            tzinfo=None
        ) - dt.timedelta(minutes=5)
        h_stale = client.get("/api/health")
        assert h_stale.status_code == 503
        assert h_stale.json()["status"] == "unhealthy"
        assert h_stale.json()["scheduler"]["ok"] is False


def test_multinode_same_name_services_isolated_by_ip_with_unified_logs(tmp_path):
    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'multinode.db'}",
        collector_mode="real",
        jwt_secret="test-secret-key-for-multinode-services-32b",
        admin_password="strong-password-123",
        agent_token="prod-agent-token",
    )
    app = create_app(settings=cfg, enable_scheduler=False)
    agent_headers = {"Authorization": "Bearer prod-agent-token"}

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "strong-password-123"},
        )
        auth_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # 10.1.60.13 节点 arrangework 端口挂掉，10.1.60.15 节点正常
        r1 = client.post(
            "/api/ingest",
            json={
                "asset_key": "prod:arrangework@10.1.60.13",
                "name": "arrangework",
                "env": "prod",
                "category": "service",
                "asset_type": "java",
                "target": "10.1.60.13:9087",
                "agent_version": "0.2.0",
                "labels": {"service": "arrangework", "host": "10.1.60.13", "port": "9087"},
                "metrics": [
                    {"name": "http.up", "value": 0.0, "unit": ""},
                    {"name": "http.error.rate_pct", "value": 100.0, "unit": "%"},
                    {"name": "service.proc.up", "value": 0.0, "unit": ""},
                ],
            },
            headers=agent_headers,
        )
        r2 = client.post(
            "/api/ingest",
            json={
                "asset_key": "prod:arrangework@10.1.60.15",
                "name": "arrangework",
                "env": "prod",
                "category": "service",
                "asset_type": "java",
                "target": "10.1.60.15:9087",
                "agent_version": "0.2.0",
                "labels": {"service": "arrangework", "host": "10.1.60.15", "port": "9087"},
                "metrics": [
                    {"name": "http.up", "value": 1.0, "unit": ""},
                    {"name": "http.latency.p95_ms", "value": 4.2, "unit": "ms"},
                    {"name": "http.error.rate_pct", "value": 0.0, "unit": "%"},
                    {"name": "service.proc.up", "value": 1.0, "unit": ""},
                    {"name": "service.proc.cpu_pct", "value": 12.5, "unit": "%"},
                    {"name": "service.proc.mem_mb", "value": 640.0, "unit": "MB"},
                ],
            },
            headers=agent_headers,
        )
        assert r1.status_code == 200 and r2.status_code == 200

        # 向 10.1.60.13 节点绑定推送日志，不应覆盖其 down 状态或拆成第三条资产
        log_r = client.post(
            "/api/ingest/logs",
            json={
                "asset_key": "prod:arrangework@10.1.60.13",
                "name": "arrangework",
                "env": "prod",
                "category": "service",
                "asset_type": "java",
                "target": "10.1.60.13:9087",
                "labels": {"service": "arrangework", "host": "10.1.60.13", "port": "9087"},
                "entries": [
                    {"level": "ERROR", "message": "java.lang.OutOfMemoryError: Java heap space"}
                ],
            },
            headers=agent_headers,
        )
        assert log_r.status_code == 200

        services = client.get("/api/assets?category=service", headers=auth_headers).json()
        assert len(services) == 2
        by_target = {s["target"]: s for s in services}
        assert by_target["10.1.60.13:9087"]["status"] == "down"
        assert by_target["10.1.60.15:9087"]["status"] == "healthy"
        assert by_target["10.1.60.15:9087"]["metrics"]["service.proc.mem_mb"]["value"] == 640.0
        assert by_target["10.1.60.15:9087"]["metrics"]["service.proc.cpu_pct"]["value"] == 12.5

        logs = client.get(
            f"/api/assets/{by_target['10.1.60.13:9087']['id']}/logs",
            headers=auth_headers,
        ).json()
        assert logs["total"] == 1
        assert "OutOfMemoryError" in logs["entries"][0]["message"]
