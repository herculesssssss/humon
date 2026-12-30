from __future__ import annotations

import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import AlertRule, Asset, NotificationChannel, utcnow
from app.services.watchdog import check_agent_heartbeats
from app.services.wecom import AlertNotificationItem, format_plain_markdown, format_wecom_markdown


def _login_headers(client: TestClient, password: str = "secret-password") -> dict:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": password})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_watchdog_ignores_log_only_service_assets(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'wd.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="tok",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        resp = client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer tok"},
            json={
                "asset_key": "quiet-java-svc",
                "name": "quiet-java",
                "env": "prod",
                "category": "service",
                "entries": [{"level": "INFO", "source": "app.log", "message": "Started"}],
            },
        )
        assert resp.status_code == 200

    with app.state.session_factory() as db:
        svc = db.query(Asset).filter(Asset.asset_key == "quiet-java-svc").first()
        assert svc is not None
        svc.last_seen_at = utcnow() - dt.timedelta(hours=2)
        db.commit()

        down_keys = check_agent_heartbeats(db, app.state.metric_store)
        assert down_keys == []
        db.refresh(svc)
        assert svc.status == "healthy"


def test_yaml_collector_settings_and_channels_sync(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
collector:
  mode: real
  interval_seconds: 30
  retention_days: 14
  max_logs_per_asset: 8000
alerting:
  group_window_seconds: 45
environments:
  - code: prod
    name: Production
channels:
  - name: SRE Feishu
    type: feishu
    webhook_url: https://open.feishu.cn/open-apis/bot/v2/hook/test-12345678
alert_rules:
  - name: Prod High CPU
    severity: critical
    channel: SRE Feishu
    selector:
      env: prod
      category: infra
    metric_name: infra.cpu.usage_pct
    operator: ">"
    threshold: 85
""",
        encoding="utf-8",
    )
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'yaml.db'}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
    )
    app = create_app(settings=settings, enable_scheduler=False)
    assert app.state.settings.collector_mode == "real"
    assert app.state.settings.collect_interval_seconds == 30
    assert app.state.settings.retention_days == 14
    assert app.state.settings.max_logs_per_asset == 8000
    assert app.state.settings.group_window_seconds == 45

    with app.state.session_factory() as db:
        ch = db.query(NotificationChannel).filter(NotificationChannel.name == "SRE Feishu").first()
        assert ch is not None
        assert ch.channel_type == "feishu"
        rule = db.query(AlertRule).filter(AlertRule.name == "Prod High CPU").first()
        assert rule is not None
        assert rule.channel_id == ch.id


def test_alert_deep_link_uses_query_params() -> None:
    item = AlertNotificationItem(
        event_id=1,
        event_type="firing",
        severity="critical",
        env_code="prod",
        asset_id=42,
        asset_name="web-01",
        asset_target="10.0.0.11",
        rule_name="High CPU",
        metric_name="infra.cpu.usage_pct",
        operator=">",
        value=95.0,
        threshold=85.0,
        labels={"role": "web"},
        occurred_at=utcnow(),
    )
    wecom_single = format_wecom_markdown([item], "http://humon.internal")
    assert "http://humon.internal/?tab=alerts&asset=42" in wecom_single
    _, plain_single = format_plain_markdown([item], "http://humon.internal")
    assert "http://humon.internal/?tab=alerts&asset=42" in plain_single

    wecom_multi = format_wecom_markdown([item, item], "http://humon.internal")
    assert "http://humon.internal/?tab=alerts" in wecom_multi


def test_change_password_delete_asset_and_login_rate_limit(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'sec.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="tok",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        headers = _login_headers(client, "secret-password")

        # 1. 修改密码校验
        bad_pwd = client.post(
            "/api/auth/change-password",
            headers=headers,
            json={"current_password": "wrong", "new_password": "new-strong-password"},
        )
        assert bad_pwd.status_code == 400

        ok_pwd = client.post(
            "/api/auth/change-password",
            headers=headers,
            json={"current_password": "secret-password", "new_password": "new-strong-password"},
        )
        assert ok_pwd.status_code == 200
        # 旧密码失效，新密码生效
        assert client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"}).status_code == 401
        headers = _login_headers(client, "new-strong-password")

        # 2. 注册并删除孤儿 Agent 资产
        ing = client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer tok"},
            json={
                "asset_key": "ephemeral-node-99",
                "name": "ephemeral-99",
                "env": "prod",
                "metrics": [{"name": "infra.cpu.usage_pct", "value": 12.0, "unit": "%"}],
            },
        )
        assert ing.status_code == 200
        asset_id = ing.json()["asset_id"]
        del_resp = client.delete(f"/api/assets/{asset_id}", headers=headers)
        assert del_resp.status_code == 200
        assert client.get(f"/api/assets/{asset_id}", headers=headers).status_code == 404

        # 3. 连续 10 次失败登录后触发 429 限流
        for _ in range(10):
            r = client.post("/api/auth/login", json={"username": "admin", "password": "bad-password"})
            assert r.status_code == 401
        throttled = client.post(
            "/api/auth/login", json={"username": "admin", "password": "new-strong-password"}
        )
        assert throttled.status_code == 429
