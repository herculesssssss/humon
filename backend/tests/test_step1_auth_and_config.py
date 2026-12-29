from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import AlertRule, Asset, Environment
from app.services.config_sync import sync_declarative_config


def test_health_and_random_admin_password_login(tmp_path: Path) -> None:
    db_file = tmp_path / "test.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file}",
        config_path=str(tmp_path / "missing.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="",  # 触发随机密码生成
        agent_token="test-agent-token",
    )
    app = create_app(settings=settings)
    generated = app.state.generated_admin_password
    assert generated and len(generated) >= 12

    with TestClient(app) as client:
        # 健康检查
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

        # 未登录访问受保护接口返回 401
        unauth = client.get("/api/auth/me")
        assert unauth.status_code == 401

        # 错误密码登录失败
        bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad.status_code == 401

        # 使用生成的随机密码登录成功
        ok = client.post("/api/auth/login", json={"username": "admin", "password": generated})
        assert ok.status_code == 200
        token = ok.json()["access_token"]

        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["username"] == "admin"


def test_yaml_sync_is_idempotent_and_preserves_ui_and_agent_assets(tmp_path: Path) -> None:
    db_file = tmp_path / "sync.db"
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
environments:
  - code: prod
    name: Production
    region: region-a
    sort_order: 1
assets:
  - asset_key: node-yaml-01
    env: prod
    category: infra
    asset_type: host
    name: yaml-01
    collector_type: node_exporter
    target: http://10.0.0.11:9100/metrics
    labels:
      role: app
alert_rules:
  - name: High CPU
    severity: critical
    selector:
      env: prod
      category: infra
    metric_name: infra.cpu.usage_pct
    operator: ">"
    threshold: 85
    for_count: 2
""",
        encoding="utf-8",
    )

    settings = Settings(
        database_url=f"sqlite:///{db_file}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="strong-password-123",
    )
    app = create_app(settings=settings)

    with app.state.session_factory() as db:
        prod = db.query(Environment).filter(Environment.code == "prod").first()
        assert prod is not None
        assert db.query(Asset).filter(Asset.asset_key == "node-yaml-01").count() == 1
        assert db.query(AlertRule).filter(AlertRule.name == "High CPU").count() == 1

        # 模拟新增一条 Agent 自动注册资产和一条 UI 手动规则
        agent_asset = Asset(
            asset_key="agent-auto-01",
            env_id=prod.id,
            category="infra",
            asset_type="host",
            name="agent-auto-01",
            collector_type="humon_agent",
            source="agent",
        )
        ui_rule = AlertRule(
            name="UI Custom Rule",
            severity="warning",
            metric_name="infra.mem.usage_pct",
            operator=">",
            threshold=80,
            source="ui",
        )
        db.add_all([agent_asset, ui_rule])
        db.commit()

        # 再次同步一份移除了 node-yaml-01 的 YAML
        sync_declarative_config(
            db,
            {
                "environments": [{"code": "prod", "name": "Production", "region": "region-a"}],
                "assets": [],
                "alert_rules": [],
            },
        )

        # YAML 资产与规则已被清理，但 Agent 资产与 UI 规则完好无损
        assert db.query(Asset).filter(Asset.asset_key == "node-yaml-01").count() == 0
        assert db.query(AlertRule).filter(AlertRule.name == "High CPU").count() == 0
        assert db.query(Asset).filter(Asset.asset_key == "agent-auto-01").count() == 1
        assert db.query(AlertRule).filter(AlertRule.name == "UI Custom Rule").count() == 1
