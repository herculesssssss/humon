from __future__ import annotations

import asyncio
import datetime as dt

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.collectors.node_exporter import parse_prometheus_text
from app.collectors.probe import ProbeCollector, ProbeTargetConfig
from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app
from app.migrations import run_schema_migrations
from app.models import AlertRule, AlertState, Asset, AssetLatestMetric, Environment
from app.services.wecom import sanitize_url_secrets, validate_webhook_url
from app.store.base import MetricRecord
from app.store.sqlite_store import SQLiteMetricStore
from app.store.victoriametrics_store import VictoriaMetricsStore


def test_be01_webhook_ssrf_secret_masking_and_sanitization(tmp_path):
    assert validate_webhook_url("http://127.0.0.1:8428/api/v1/admin/tsdb/delete_series")[0] is False
    assert validate_webhook_url("http://169.254.169.254/latest/meta-data/")[0] is False
    assert validate_webhook_url("http://10.0.0.5/hook")[0] is False
    assert validate_webhook_url("file:///etc/passwd")[0] is False
    assert validate_webhook_url("http://10.0.0.5/hook", allow_private=True)[0] is True
    # 云元数据 link-local 即便开启 allow_private 也必须拦截
    assert validate_webhook_url("http://169.254.169.254/latest/meta-data/", allow_private=True)[0] is False
    assert validate_webhook_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc123456")[0] is True

    masked = sanitize_url_secrets(
        "ConnectError: https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=secret99887766 failed"
    )
    assert "secret99887766" not in masked
    assert "key=secr****" in masked

    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'ssrf.db'}",
        collector_mode="real",
        jwt_secret="qa-test-secret-32-bytes-minimum-key",
        admin_password="AdminPass!123",
        allow_private_webhooks=False,
    )
    app = create_app(settings=cfg, enable_scheduler=False)
    with TestClient(app) as client:
        tok = client.post(
            "/api/auth/login", json={"username": "admin", "password": "AdminPass!123"}
        ).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        # 拦截内网 SSRF 地址
        r_ssrf = client.post(
            "/api/alerts/channels",
            headers=hdr,
            json={
                "name": "Bad SSRF",
                "channel_type": "webhook",
                "webhook_url": "http://127.0.0.1:8428/api/v1/import",
                "is_enabled": True,
            },
        )
        assert r_ssrf.status_code == 400

        # 正常创建公网渠道：响应不得包含明文 webhook_url
        r_ok = client.post(
            "/api/alerts/channels",
            headers=hdr,
            json={
                "name": "WeCom Ops",
                "channel_type": "wecom",
                "webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=supersecretkey99",
                "is_enabled": True,
            },
        )
        assert r_ok.status_code == 201
        body = r_ok.json()
        assert "webhook_url" not in body
        assert "supersecretkey99" not in body["webhook_preview"]

        # P2: 重名更新返回 409 而非 500；无效 channel_id 建规则返回 400 而非 500
        r_ch2 = client.post(
            "/api/alerts/channels",
            headers=hdr,
            json={
                "name": "WeCom Ops 2",
                "channel_type": "wecom",
                "webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=anothersecret88",
                "is_enabled": True,
            },
        )
        assert r_ch2.status_code == 201
        r_dup_upd = client.put(
            f"/api/alerts/channels/{r_ch2.json()['id']}",
            headers=hdr,
            json={"name": "WeCom Ops", "channel_type": "wecom", "is_enabled": True},
        )
        assert r_dup_upd.status_code == 409

        r_bad_ch = client.post(
            "/api/alerts/rules",
            headers=hdr,
            json={
                "name": "Bad Channel Ref",
                "severity": "warning",
                "selector": {"env": "prod"},
                "metric_name": "infra.cpu.usage_pct",
                "operator": ">",
                "threshold": 80.0,
                "channel_id": 99999,
            },
        )
        assert r_bad_ch.status_code == 400


def test_be02_jwt_revocation_on_password_change_and_migration(tmp_path):
    # 验证 002 迁移兼容老 users 表
    leg_engine = create_db_engine(f"sqlite:///{tmp_path / 'legacy_users.db'}")
    with leg_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(64), password_hash VARCHAR(256))"
            )
        )
    applied = run_schema_migrations(leg_engine)
    assert "002_add_user_token_version" in applied
    assert "token_version" in {c["name"] for c in inspect(leg_engine).get_columns("users")}
    leg_engine.dispose()

    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'revocation.db'}",
        collector_mode="real",
        jwt_secret="qa-revocation-secret-32-bytes-key",
        admin_password="OldPassword!123",
    )
    app = create_app(settings=cfg, enable_scheduler=False)
    with TestClient(app) as client:
        old_tok = client.post(
            "/api/auth/login", json={"username": "admin", "password": "OldPassword!123"}
        ).json()["access_token"]
        old_hdr = {"Authorization": f"Bearer {old_tok}"}
        assert client.get("/api/auth/me", headers=old_hdr).status_code == 200

        # 相同密码或空白密码应拒绝
        assert (
            client.post(
                "/api/auth/change-password",
                headers=old_hdr,
                json={"current_password": "OldPassword!123", "new_password": "OldPassword!123"},
            ).status_code
            == 400
        )

        # 修改密码后旧 Token 立即 401 吊销，返回的新 Token 可继续使用
        r_chg = client.post(
            "/api/auth/change-password",
            headers=old_hdr,
            json={"current_password": "OldPassword!123", "new_password": "NewPassword!456"},
        )
        assert r_chg.status_code == 200
        fresh_tok = r_chg.json()["access_token"]
        assert client.get("/api/auth/me", headers=old_hdr).status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {fresh_tok}"}).status_code == 200


def test_be03_be04_vm_unlocks_sqlite_before_io_and_nan_inf_blocked(tmp_path):
    # BE-04: Prometheus 解析过滤 NaN 与 ±Inf
    samples = parse_prometheus_text(
        'node_cpu_seconds_total{mode="idle"} +Inf\n'
        'node_cpu_seconds_total{mode="user"} -Inf\n'
        'node_cpu_seconds_total{mode="system"} NaN\n'
        'node_load1 1.25\n'
    )
    assert len(samples) == 1 and samples[0].name == "node_load1"

    # BE-03: VM POST 发生时 SQLite 快照已提交（另一会话立即可见且不撞写锁）
    engine = create_db_engine(f"sqlite:///{tmp_path / 'vm_lock.db'}")
    Base.metadata.create_all(bind=engine)
    factory = create_session_factory(engine)
    with factory() as db:
        env = Environment(code="prod", name="Prod", region="az-a")
        db.add(env)
        db.flush()
        asset = Asset(
            asset_key="vm-node-1", env_id=env.id, category="infra", name="vm-node-1", target="10.0.0.1"
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id

    seen_in_second_conn = {"count": 0}

    def vm_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/import":
            # 在 VM HTTP 请求执行期间，使用独立会话读/写 SQLite，验证无写锁阻塞
            with factory() as db2:
                seen_in_second_conn["count"] = db2.query(AssetLatestMetric).count()
            return httpx.Response(204)
        return httpx.Response(200)

    vm_store = VictoriaMetricsStore("http://vm.local:8428", transport=httpx.MockTransport(vm_handler))
    now = dt.datetime(2026, 12, 30, 14, 0, 0)
    # 同时验证分片写入 220 条指标不触发 SQLite 变量上限
    records = [
        MetricRecord(asset_id, f"custom.m.{i}", float(i), "", now) for i in range(220)
    ]
    with factory() as db:
        written = vm_store.write_batch(db, records)
        assert written == 220
    assert seen_in_second_conn["count"] == 220
    vm_store.close()
    engine.dispose()


def test_be05_be06_be09_be10_proxy_probe_ghost_alerts_and_auth_order(tmp_path):
    # BE-06: 非法端口配置不会抛出未捕获 ValueError
    pc = ProbeCollector()
    res = asyncio.run(
        pc.probe_tcp_target("bad-tcp", ProbeTargetConfig(collector_type="tcp_probe", target="10.0.0.1:notaport"))
    )
    vals = dict((k, v) for k, v, _ in res)
    assert vals["http.up"] == 0.0

    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'guards.db'}",
        collector_mode="real",
        jwt_secret="qa-guards-secret-32-bytes-key-abc",
        admin_password="GuardPass!123",
        agent_token="guard-agent-tok",
        trust_proxy=True,
        max_ingest_bytes=128,
    )
    app = create_app(settings=cfg, enable_scheduler=False)
    with TestClient(app) as client:
        # BE-10: 未鉴权大包应直接 401（鉴权先于流式读取）
        r_unauth = client.post(
            "/api/ingest",
            content=b"x" * 512,
            headers={"Authorization": "Bearer wrong-tok", "Content-Type": "application/json"},
        )
        assert r_unauth.status_code == 401

        # BE-04: NaN 指标被 Pydantic 拦截 422
        r_nan = client.post(
            "/api/ingest",
            content=b'{"asset_key":"a1","env":"prod","metrics":[{"name":"m","value":NaN}]}',
            headers={"Authorization": "Bearer guard-agent-tok", "Content-Type": "application/json"},
        )
        assert r_nan.status_code == 422

        # BE-05: trust_proxy=True 时取最右侧可信代理 IP，伪造左侧 IP 仍触发 429
        for i in range(10):
            r = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong"},
                headers={"X-Forwarded-For": f"1.2.3.{i}, 203.0.113.50"},
            )
            assert r.status_code == 401
        assert (
            client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong"},
                headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.50"},
            ).status_code
            == 429
        )

        # 清空桶后登录成功应彻底弹出该 IP 键（无空 deque 残留）
        app.state._login_fail_buckets.clear()
        tok = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "GuardPass!123"},
            headers={"X-Forwarded-For": "203.0.113.50"},
        ).json()["access_token"]
        assert "203.0.113.50" not in app.state._login_fail_buckets
        hdr = {"Authorization": f"Bearer {tok}"}

        # BE-09: 禁用触发中规则后，僵尸告警自动清零不再出现在 /api/alerts/active
        r_rule = client.post(
            "/api/alerts/rules",
            headers=hdr,
            json={
                "name": "Ghost Check",
                "severity": "critical",
                "selector": {"env": "prod", "category": "infra"},
                "metric_name": "infra.cpu.usage_pct",
                "operator": ">",
                "threshold": 80.0,
                "for_count": 1,
            },
        )
        assert r_rule.status_code == 201
        rule_id = r_rule.json()["id"]

        client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer guard-agent-tok"},
            json={
                "asset_key": "ghost-host",
                "env": "prod",
                "category": "infra",
                "metrics": [{"name": "infra.cpu.usage_pct", "value": 95.0, "unit": "%"}],
            },
        )
        with app.state.session_factory() as db:
            app.state.alert_engine.evaluate(db, app.state.metric_store)
        assert len(client.get("/api/alerts/active", headers=hdr).json()) == 1

        # 禁用该规则并评估 -> 活跃告警清空且 AlertState 归位 ok
        client.put(
            f"/api/alerts/rules/{rule_id}",
            headers=hdr,
            json={
                "name": "Ghost Check",
                "severity": "critical",
                "selector": {"env": "prod", "category": "infra"},
                "metric_name": "infra.cpu.usage_pct",
                "operator": ">",
                "threshold": 80.0,
                "for_count": 1,
                "is_enabled": False,
            },
        )
        with app.state.session_factory() as db:
            app.state.alert_engine.evaluate(db, app.state.metric_store)
            st = db.query(AlertState).filter(AlertState.rule_id == rule_id).first()
            assert st is not None and st.status == "ok"
        assert len(client.get("/api/alerts/active", headers=hdr).json()) == 0
