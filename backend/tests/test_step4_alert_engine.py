from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path
from typing import List

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models import AlertEvent, AlertState, Asset, Environment, MetricSample
from app.services.wecom import WeComNotifier


def _build_mock_wecom(captured: List[dict], fail: bool = False) -> WeComNotifier:
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append({"url": str(request.url), "body": body})
        if fail:
            return httpx.Response(200, json={"errcode": 93000, "errmsg": "invalid webhook"})
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    return WeComNotifier(transport=httpx.MockTransport(_handler))


def _auth_headers(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "admin-password"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_alert_debounce_grouping_cooldown_silence_and_recovery(tmp_path: Path) -> None:
    sent_messages: List[dict] = []
    notifier = _build_mock_wecom(sent_messages)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'alerts.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="admin-password",
        agent_token="agent-secret",
        collector_mode="real",
        group_window_seconds=20,
    )
    app = create_app(settings=settings, enable_scheduler=False, wecom_notifier=notifier)

    with TestClient(app) as client:
        headers = _auth_headers(client)

        # 1. 创建企业微信渠道并测试连通性
        ch_resp = client.post(
            "/api/alerts/channels",
            headers=headers,
            json={
                "name": "Ops WeCom Group",
                "channel_type": "wecom",
                "webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=demo-test-key",
                "is_enabled": True,
            },
        )
        assert ch_resp.status_code == 201
        channel_id = ch_resp.json()["id"]

        test_resp = client.post(f"/api/alerts/channels/{channel_id}/test", headers=headers)
        assert test_resp.status_code == 200
        assert test_resp.json()["ok"] is True
        assert len(sent_messages) == 1
        sent_messages.clear()

        # 2. 创建一条基于 Label Selector 的规则（for_count=2, cooldown=300s）
        rule_resp = client.post(
            "/api/alerts/rules",
            headers=headers,
            json={
                "name": "Prod Infra CPU High",
                "severity": "critical",
                "selector": {"env": "prod", "category": "infra", "role": "api"},
                "metric_name": "infra.cpu.usage_pct",
                "operator": ">",
                "threshold": 85.0,
                "for_count": 2,
                "cooldown_seconds": 300,
                "group_window_seconds": 20,
                "channel_id": channel_id,
                "is_enabled": True,
            },
        )
        assert rule_resp.status_code == 201
        rule_id = rule_resp.json()["id"]

        # 3. 通过 /api/ingest 注册两台匹配节点 + 一台不匹配节点
        for key, role in [("api-01", "api"), ("api-02", "api"), ("db-01", "db")]:
            r = client.post(
                "/api/ingest",
                headers={"Authorization": "Bearer agent-secret"},
                json={
                    "asset_key": key,
                    "name": key,
                    "env": "prod",
                    "category": "infra",
                    "labels": {"role": role},
                    "metrics": [{"name": "infra.cpu.usage_pct", "value": 92.0, "unit": "%"}],
                },
            )
            assert r.status_code == 200

        base_time = dt.datetime(2026, 12, 28, 10, 0, 0)
        engine = app.state.alert_engine
        store = app.state.metric_store

        # 4. 第 1 次评估：命中阈值但 for_count=2，应进入 pending 不发消息
        with app.state.session_factory() as db:
            stats1 = engine.evaluate(db, store, now=base_time)
            assert stats1["evaluated"] == 2  # db-01 不匹配 role=api
            assert stats1["fired"] == 0
            asyncio.run(engine.flush_due_batches(db, now=base_time + dt.timedelta(seconds=30)))
            assert len(sent_messages) == 0

            # 5. 第 2 次评估：连续命中达到 2 次 -> 两个资产同时 firing，短窗口合并为 1 条企微消息！
            t2 = base_time + dt.timedelta(seconds=15)
            stats2 = engine.evaluate(db, store, now=t2)
            assert stats2["fired"] == 2
            # 窗口未到期前不发送
            asyncio.run(engine.flush_due_batches(db, now=t2 + dt.timedelta(seconds=5)))
            assert len(sent_messages) == 0
            # 窗口到期后合并成 1 条推送
            sent_batches = asyncio.run(engine.flush_due_batches(db, now=t2 + dt.timedelta(seconds=25)))
            assert sent_batches == 1
            assert len(sent_messages) == 1
            content = sent_messages[0]["body"]["markdown"]["content"]
            assert "合并通知" in content
            assert "api-01" in content and "api-02" in content

            # 6. 冷却期内（+60s < 300s）继续超阈值 -> 不重复刷屏
            t3 = t2 + dt.timedelta(seconds=60)
            engine.evaluate(db, store, now=t3)
            asyncio.run(engine.flush_due_batches(db, now=t3 + dt.timedelta(seconds=30)))
            assert len(sent_messages) == 1

        # 7. 测试 Ack 与 Silence API
        active = client.get("/api/alerts/active", headers=headers).json()
        assert len(active) == 2
        api01_id = next(a["asset_id"] for a in active if a["asset_key"] == "api-01")
        api02_id = next(a["asset_id"] for a in active if a["asset_key"] == "api-02")

        ack = client.post(f"/api/alerts/states/{rule_id}/{api01_id}/ack", headers=headers)
        assert ack.status_code == 200
        assert ack.json()["acked_by"] == "admin"

        # 静默 api-01（120 分钟），超冷却期后仅 api-02 会复发，api-01 被抑制
        sil = client.post(
            f"/api/alerts/states/{rule_id}/{api01_id}/silence",
            headers=headers,
            json={"minutes": 120},
        )
        assert sil.status_code == 200

        with app.state.session_factory() as db:
            # 将 api-01 静默时间对齐到测试时钟 t4 之后，验证静默抑制
            st1 = (
                db.query(AlertState)
                .filter(AlertState.rule_id == rule_id, AlertState.asset_id == api01_id)
                .first()
            )
            t4 = base_time + dt.timedelta(seconds=400)
            st1.silenced_until = t4 + dt.timedelta(minutes=30)
            db.commit()

            engine.evaluate(db, store, now=t4)
            asyncio.run(engine.flush_due_batches(db, now=t4 + dt.timedelta(seconds=30)))
            assert len(sent_messages) == 2
            repeat_md = sent_messages[1]["body"]["markdown"]["content"]
            assert "api-02" in repeat_md
            assert "api-01" not in repeat_md

        # 8. api-02 指标恢复正常 -> 自动发送恢复通知
        r_ok = client.post(
            "/api/ingest",
            headers={"Authorization": "Bearer agent-secret"},
            json={
                "asset_key": "api-02",
                "name": "api-02",
                "env": "prod",
                "category": "infra",
                "labels": {"role": "api"},
                "metrics": [{"name": "infra.cpu.usage_pct", "value": 35.0, "unit": "%"}],
            },
        )
        assert r_ok.status_code == 200

        with app.state.session_factory() as db:
            t5 = base_time + dt.timedelta(seconds=460)
            stats5 = engine.evaluate(db, store, now=t5)
            assert stats5["resolved"] == 1
            asyncio.run(engine.flush_due_batches(db, now=t5 + dt.timedelta(seconds=30)))
            assert len(sent_messages) == 3
            assert "恢复" in sent_messages[2]["body"]["markdown"]["content"]

        # 9. 事件审计日志可见 sent 记录
        events = client.get("/api/alerts/events?env=prod", headers=headers).json()
        assert any(ev["event_type"] == "resolved" and ev["notify_status"] == "sent" for ev in events)
        assert any(ev["event_type"] == "acked" for ev in events)
