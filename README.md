# Humon

**狐獴哨兵 · Human-friendly Ops Monitoring**

[中文](README.md) | [English](README.en.md)

**Humon** 取意警觉站岗的狐獴（Húmēng）与 `Monitoring`，是一个面向中小团队与内网基础设施的**轻量级开源运维监控工作台**（`Apache-2.0`）。  
它借鉴大型可观测平台的核心抽象（`Asset + Labels` 标签模型、Alertmanager 风格防抖/分组合并、Config-as-Code 声明式配置），同时保持单容器服务端 + 单二进制 Go Agent 的极简部署形态。

## 核心特性

- **深色专业监控工作台**：高对比语义状态色、等宽数字对齐、Recharts 历史趋势下钻抽屉（USE / RED 黄金信号），内置**中 / 英双语界面**（默认中文）。
- **三源统一采集入库**：
  - **`humon-agent`（Go 单二进制 · Push）**：仅 ~6.5MB、零依赖，采集 CPU / 内存 / 磁盘 / 网络 / 负载，支持 Bearer Token 鉴权、**启动即自动注册资产**、随机抖动错峰，服务端心跳看门狗自动判定离线。
  - **`MockCollector`**：开箱即用的中性演示数据，支持一键注入异常尖峰验证告警闭环。
  - **`NodeExporterCollector`（Pull）**：兼容存量 Prometheus `node_exporter`（`:9100/metrics`）抓取与 Counter 差值计算。
- **精简版 Alertmanager 引擎**：支持 Label Selector 规则匹配、连续触发 `for_count` 防抖、冷却期抑制、短窗口**分组合并防刷屏**、认领（Ack）、静默（Silence）、恢复自动通知，以及**企业微信群机器人 Webhook** 推送与连通性测试。
- **公私彻底分离**：支持挂载私有 `.env` 与 `config.yaml`（均已加入 `.gitignore`），升级镜像与私有配置零冲突。
- **极简存储与演进**：默认 `SQLite (WAL)` 零外部依赖，通过薄抽象 `MetricStore` 预留未来向 VictoriaMetrics / PostgreSQL 演进的空间。

## 架构概览

```mermaid
flowchart LR
    UI["React + Vite + TS + Recharts<br/>(深色双语工作台)"] -->|REST + JWT| Server["Humon Server (FastAPI)"]
    Agent["humon-agent (Go 单二进制)"] -->|HTTP Push /api/ingest| Server
    Exporter["node_exporter :9100/metrics"] -.->|可选 Pull| Server
    Server --> DB[("SQLite WAL")]
    Server -->|防抖 · 分组合并 · 恢复| WeCom["企业微信 Webhook"]
```

## 快速开始（Docker Compose 一键体验）

```bash
cp .env.example .env
# 建议修改 .env 中的 HUMON_JWT_SECRET、HUMON_ADMIN_PASSWORD 与 HUMON_AGENT_TOKEN
docker compose up -d --build
```

打开浏览器访问 `http://localhost:8000` 即可登录。  
若 `.env` 中未设置 `HUMON_ADMIN_PASSWORD`，服务端首次启动会自动生成一个随机强密码并打印在容器日志中（`docker compose logs humon`）。

## 部署 Go 轻量采集端（`humon-agent`）

1. 在本地或 CI 中交叉编译静态单文件：
```bash
cd agent
make build-linux-amd64
# 输出：agent/bin/humon-agent-linux-amd64
```

2. 将单文件拷贝至内网目标 Linux 服务器并启动（无需开放目标机入站端口，启动后自动出现在面板中）：
```bash
HUMON_SERVER=http://10.0.0.10:8000 \
HUMON_TOKEN=your-agent-token \
HUMON_ENV=prod \
HUMON_LABELS=role=api,zone=az-a \
./humon-agent-linux-amd64
```

## 本地开发

```bash
# 1. 启动后端（Python 3.9+）
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
PYTHONPATH=backend HUMON_ADMIN_PASSWORD=dev-pass HUMON_AGENT_TOKEN=dev-token \
  backend/.venv/bin/uvicorn app.main:app --reload --port 8000

# 2. 启动前端（Node 20+）
cd frontend && npm install && npm run dev

# 3. 本地测试 Go Agent 上报本机指标
cd agent && go run ./cmd/humon-agent --server http://127.0.0.1:8000 --token dev-token --env prod
```

## 关键环境变量

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `HUMON_COLLECTOR_MODE` | 采集模式：`mock` / `real` / `hybrid` | `mock` |
| `HUMON_JWT_SECRET` | JWT 签名密钥（生产必填随机强串） | 启动随机生成 |
| `HUMON_ADMIN_USERNAME` | 初始管理员用户名 | `admin` |
| `HUMON_ADMIN_PASSWORD` | 初始管理员密码（留空则首次启动生成并打印日志） | 空 |
| `HUMON_AGENT_TOKEN` | `humon-agent` 上报鉴权 Bearer Token | 空 |
| `HUMON_PUBLIC_BASE_URL` | 企业微信告警消息中的面板跳转地址（如内网域名） | `http://localhost:5173` |
| `HUMON_RETENTION_DAYS` | SQLite 指标样本保留天数 | `7` |
| `HUMON_GROUP_WINDOW_SECONDS` | 同批次告警合并推送窗口（秒） | `20` |

## 开源协议

本项目基于 [Apache-2.0 License](LICENSE) 开源。
