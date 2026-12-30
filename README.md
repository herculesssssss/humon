<div align="center">
  <img src="docs/assets/logo.svg" alt="Humon Logo" width="76" height="76" />
  <h1>Humon · 狐獴哨兵</h1>
  <p><strong>开箱即用的轻量级全栈运维监控与日志排障工作台</strong></p>
  <p>
    单容器服务端 · 零依赖 Go 单二进制 Agent · 主机 / MySQL / Redis / 接口拨测 / Java 日志 · 多渠道告警闭环
  </p>

  <p>
    <a href="README.md"><strong>简体中文</strong></a> ·
    <a href="README.en.md">English</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#功能全景">功能全景</a> ·
    <a href="#声明式配置-configyaml">配置手册</a> ·
    <a href="#生产部署-humon-agent">Agent 部署</a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/License-Apache_2.0-111111?style=flat-square" alt="Apache-2.0 License" />
    <img src="https://img.shields.io/badge/Backend-FastAPI_%7C_Python_3.12-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Agent-Go_1.22%2B-00ADD8?style=flat-square&logo=go&logoColor=white" alt="Go Agent" />
    <img src="https://img.shields.io/badge/Frontend-React_%7C_TypeScript_%7C_Tailwind-111111?style=flat-square&logo=react&logoColor=61DAFB" alt="React" />
    <img src="https://img.shields.io/badge/Storage-SQLite_WAL-3ECF8E?style=flat-square&logo=sqlite&logoColor=111111" alt="SQLite WAL" />
    <img src="https://img.shields.io/badge/Deploy-Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  </p>
</div>

<br />

<div align="center">
  <img src="docs/screenshots/overview.png" alt="Humon Overview Workbench" width="100%" />
</div>

---

## 为什么做 Humon？

中小团队和内网业务上监控时，往往会陷入两难：要么搭一整套 **Prometheus + Grafana + Alertmanager + Loki + 各种 Exporter**（组件多、维护重、光是画大盘和配路由就耗去一周），要么买昂贵的商用 APM。

**Humon（狐獴哨兵）** 借鉴大型可观测平台的核心抽象（`Asset + Labels` 标签模型、Alertmanager 风格防抖与分组合并、Config-as-Code 声明式配置），同时把部署复杂度压缩到极致——**一条 `docker compose up` 启动全部服务端，一个 6.5MB 无依赖 Go 单二进制纳管内网主机与 Java 日志**。

| 维度 | 传统自建栈（Prom + Grafana + Loki + Exporters） | **Humon** |
| :--- | :--- | :--- |
| **部署形态** | 5+ 容器与独立存储，配置分散 | **1 个服务端容器 + 1 个 Go 单文件 Agent** |
| **主机与多盘监控** | 需手工编排 Dashboard 与挂载点过滤 | 自动发现系统盘 `/` 与数据盘 `/data`、Inode、IO 与关键进程 |
| **数据库监控** | 需分别部署 `mysqld_exporter` / `redis_exporter` | **支持零部署直连 MySQL / Redis**，也兼容存量 `mysqld_exporter` |
| **Java 服务日志** | 需额外搭建 Promtail + Loki + 多行堆栈正则 | **Agent 原生 tail + 自动合并 Java 多行异常堆栈**，环形留存防撑爆 |
| **告警与发版维护** | 需手写 Alertmanager YAML 路由与静默规则 | 开箱即用防抖 / 冷却 / 合并 / **发版维护窗口** / 企微·钉钉·飞书·Webhook |

---

## 界面预览

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/infra-disks.png" alt="Infrastructure & Multi-Disk" />
      <p align="center"><sub><strong>基础设施 & 多盘分区明细</strong> — 自动区分系统盘与数据盘容量、Inode 与磁盘 IO</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/databases.png" alt="Databases & MySQL Metrics" />
      <p align="center"><sub><strong>数据库与中间件</strong> — 统一实例表、缓存命中率、MySQL 主从状态与行锁/死锁趋势</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/service-logs.png" alt="Java Service Logs & Stack Traces" />
      <p align="center"><sub><strong>应用服务日志终端</strong> — 全量级别筛选、关键词检索、Java 多行堆栈折叠展开与一键复制</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/alerts.png" alt="Alert Center & Maintenance Windows" />
      <p align="center"><sub><strong>告警中心与维护窗口</strong> — 阈值规则、发版定时静默窗口与企微 / 钉钉 / 飞书 / Webhook</sub></p>
    </td>
  </tr>
</table>

---

## 功能全景

### 1. 基础设施观测（Push + Pull 双模）
- **Go 轻量采集端 (`humon-agent`)**：单静态二进制、零外部依赖、Bearer Token 鉴权、启动即自动注册资产，服务端心跳看门狗自动判定主机离线。
- **精细磁盘与进程监控**：自动过滤 `tmpfs`/`overlay`/`/boot` 并按块设备去重，区分系统盘（`/`）与所有数据盘（`/data` 等）容量、**Inode 占比**、**磁盘 IO Util% / IOPS**，支持 `--watch-procs` 盯防 `java`、`nginx`、`mysqld` 等关键进程存活。
- **兼容存量 Prometheus**：原生支持 `node_exporter`（`:9100/metrics`）抓取与 Counter 差值计算。

### 2. 数据库与中间件监控（MySQL & Redis）
- **MySQL 实例 + 主从复制监控**：同时支持 **零部署直连 Pull（`mysql`）** 与 **Prometheus `mysqld_exporter` Pull**。自动兼容 MySQL 5.7 `SHOW SLAVE STATUS` 与 8.0+ `SHOW REPLICA STATUS`，采集连接占比、运行线程 `Threads_running`、QPS/TPS、慢查速率、InnoDB 缓冲池命中率、**行锁等待与死锁速率**，以及主从 IO/SQL 线程状态、延迟与报错原文（无主从的单机/主库自动静默不误报）。
- **Redis 零依赖直连监控**：纯标准库 RESP 协议（支持密码/ACL/TLS），采集内存使用率、碎片率、缓存命中率、连接数、阻塞客户端、QPS 与从库链路状态。

### 3. 应用服务、拨测与 Java 日志排障
- **HTTP / TCP 主动拨测 + SSL 证书检测**：滚动统计接口 P50/P95 延迟、状态码与错误率；对 `https://` 目标自动检测 **TLS 证书剩余有效期**，临期自动告警。
- **Spring Boot Actuator JVM 观测**：直接拉取 `/actuator/prometheus`，监控 JVM 堆内存占比、GC 暂停耗时、活跃线程数与 HTTP 5xx 错误率。
- **宿主机 Java 服务日志采集**：Agent 追踪本地日志文件（自动跟进 `logrotate` 轮转与 `copytruncate` 截断），内置 Spring Boot / Logback / Log4j2 **多行异常堆栈自动合并**，服务端环形上限留存防撑爆 SQLite，前端提供高对比终端画布、实时跟踪（`tail`）与堆栈折叠复制。

### 4. 告警引擎与运维工作流
- **Alertmanager 风格引擎**：Label Selector 精准匹配、连续命中防抖（`for_count`）、冷却抑制、短窗口分组合并防刷屏、认领（Ack）、单条静默、故障恢复自动通知（带直达对应资产抽屉的深链接）。
- **发版维护窗口（Maintenance Windows）**：按 `env` 或任意标签一键开启 30m / 1h / 2h / 4h 发版静默，上线重启期间不再炸群。
- **多渠道通知路由**：开箱支持 **企业微信、钉钉、飞书、通用 JSON Webhook**，支持渠道连通性测试与 Webhook Token 自动脱敏。
- **安全与效率细节**：`config.yaml` 支持 `${ENV_VAR}` 占位符注入密码与**在线热重载（免重启生效）**；`⌘K` 全局命令面板；共享时间准线多图联动；登录接口内置 IP 防爆破限流、Web 在线改密码与孤儿下线资产一键清理。

---

## 系统架构

```mermaid
flowchart LR
    subgraph Sources["采集源 · Collectors"]
        direction TB
        Agent["humon-agent (Go 单二进制)<br/>主机 / 多盘 / Inode / 进程 / Java 日志"]
        NodeExp["node_exporter :9100"]
        DB["MySQL / mysqld_exporter / Redis"]
        Svc["HTTP·TCP·SSL 拨测 / Spring Actuator"]
    end

    subgraph Server["Humon Server (FastAPI 单容器)"]
        direction TB
        Ingest["Push Ingest API<br/>/api/ingest · /api/ingest/logs"]
        Puller["Async Pull Schedulers<br/>MySQL · Redis · Probe · Actuator"]
        Reload["Config-as-Code<br/>config.yaml + 在线热重载"]
        Engine["Alert Engine<br/>防抖 · 合并 · 维护窗口 · 恢复"]
        UI["React SPA 工作台<br/>Supabase 浅色 · 中英双语 · ⌘K"]
    end

    subgraph Store["轻量存储"]
        SQLite[("SQLite WAL<br/>MetricSamples · LogEntries")]
    end

    subgraph Notify["多渠道通知"]
        Channels["企业微信 · 钉钉 · 飞书 · Webhook"]
    end

    Agent -->|HTTPS Push + Bearer Token| Ingest
    Puller -.->|Pull| NodeExp
    Puller -.->|Read-Only Pull| DB
    Puller -.->|Probe / Scrape| Svc
    Ingest --> SQLite
    Puller --> SQLite
    Reload --> Puller
    Reload --> Engine
    SQLite --> Engine
    SQLite --> UI
    Engine -->|Grouped Markdown / Card| Channels
```

---

## 快速开始

### 方式一：Docker Compose 一键部署（推荐）

```bash
git clone https://github.com/herculesssssss/humon.git
cd humon

cp .env.example .env
# 编辑 .env：务必配置随机的 HUMON_JWT_SECRET 与 HUMON_AGENT_TOKEN
# 生产接入真实目标时，复制 config.example.yaml 为 config.yaml 并在 docker-compose.yml 中取消挂载注释
docker compose up -d --build
```

打开浏览器访问 `http://localhost:8000` 登录：
- 若 `.env` 未设置 `HUMON_ADMIN_PASSWORD`，首次启动会自动生成强随机密码并打印在容器日志中（`docker compose logs humon`），登录后可在左下角点击钥匙图标在线修改密码。

### 方式二：本地源码开发

```bash
# 1. 启动后端（Python 3.9+）
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
PYTHONPATH=backend HUMON_ADMIN_PASSWORD=dev-pass HUMON_AGENT_TOKEN=dev-token \
  backend/.venv/bin/uvicorn app.main:app --reload --port 8000

# 2. 启动前端（Node 20+）
npm --prefix frontend install
npm --prefix frontend run dev
```

访问 `http://localhost:5173`，使用 `admin` / `dev-pass` 登录即可体验完整演示数据（含模拟异常尖峰、多盘明细与 Java 异常堆栈日志）。

---

## 生产部署 `humon-agent`

1. **交叉编译静态单二进制**（无 glibc 版本依赖）：
```bash
cd agent
make build-linux-amd64   # 或 make build-linux-arm64
# 产物：agent/bin/humon-agent-linux-amd64
```

2. **通过 `systemd` 托管运行**（亦可在 Humon 页面左下角「接入 Agent」中一键可视化生成）：
```bash
sudo install -m 0755 ./humon-agent-linux-amd64 /usr/local/bin/humon-agent
sudo tee /etc/humon-agent.env >/dev/null <<'EOF'
HUMON_SERVER=http://10.0.0.10:8000
HUMON_TOKEN=<YOUR_AGENT_TOKEN>
HUMON_ENV=prod
HUMON_LABELS=role=api,zone=az-a
# 可选：关键进程存活监控（逗号分隔）
HUMON_WATCH_PROCS=java,nginx
# 可选：宿主机 Java 本地日志文件实时采集（自动合并多行异常堆栈）
HUMON_LOG_SOURCES=order-service=/data/logs/order-service/app.log
EOF
sudo chmod 600 /etc/humon-agent.env

sudo tee /etc/systemd/system/humon-agent.service >/dev/null <<'EOF'
[Unit]
Description=Humon Lightweight Monitoring Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/humon-agent.env
ExecStart=/usr/local/bin/humon-agent
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload && sudo systemctl enable --now humon-agent
```

---

## 声明式配置 (`config.yaml`)

复制 [config.example.yaml](config.example.yaml) 为 `config.yaml`（已被 `.gitignore` 忽略）。支持 `${ENV_VAR}` 与 `${ENV_VAR:-default}` 环境变量展开，**数据库与渠道密码仅驻留采集器内存，绝不落库或暴露给前端**。修改后可点击页面左上角运行态徽标（或按 `⌘K` 搜「重载配置」）**免重启热重载**。

```yaml
collector:
  mode: real                  # mock | real | hybrid
  interval_seconds: 15
  retention_days: 7

alerting:
  group_window_seconds: 20

channels:
  - name: "SRE 告警群"
    type: wecom               # wecom | dingtalk | feishu | webhook
    webhook_url: "${WECOM_SRE_WEBHOOK}"

assets:
  # MySQL 直连采集（仅需最小只读权限：PROCESS + REPLICATION CLIENT）
  - asset_key: prod-mysql-replica
    env: prod
    category: db
    asset_type: mysql
    name: mysql-replica-01
    collector_type: mysql
    target: 10.0.0.22:3306
    mysql:
      user: humon_monitor
      password: "${MYSQL_MON_PASS}"
    labels: { engine: mysql, role: replica }

  # Redis 直连采集（零依赖 RESP 协议）
  - asset_key: prod-redis-01
    env: prod
    category: db
    asset_type: redis
    name: redis-cache-01
    collector_type: redis
    target: 10.0.0.24:6379
    redis:
      password: "${REDIS_MON_PASS}"
    labels: { engine: redis, role: cache }

  # HTTPS 接口拨测 + SSL 证书到期监控
  - asset_key: prod-api-gw
    env: prod
    category: service
    asset_type: http
    name: api-gateway
    collector_type: http_probe
    target: https://api.example.com/health
    probe: { expected_status: 200, check_ssl: true }

  # Spring Boot Actuator JVM 观测
  - asset_key: prod-order-java
    env: prod
    category: service
    asset_type: java
    name: order-service
    collector_type: spring_actuator
    target: http://10.0.0.35:8080/actuator/prometheus
```

---

## 环境变量说明

| 变量 | 说明 | 默认值 |
| :--- | :--- | :--- |
| `HUMON_COLLECTOR_MODE` | 采集模式：`mock` / `real` / `hybrid`（环境变量优先于 `config.yaml`） | `mock` |
| `HUMON_JWT_SECRET` | JWT 签名密钥（**生产必填固定随机强串**，避免重启掉线） | 启动随机生成 |
| `HUMON_JWT_EXPIRE_MINUTES` | 登录 Token 有效期（分钟） | `720` |
| `HUMON_ADMIN_USERNAME` | 初始管理员用户名 | `admin` |
| `HUMON_ADMIN_PASSWORD` | 初始密码（留空则首次启动生成并打印日志） | 空 |
| `HUMON_AGENT_TOKEN` | `humon-agent` 指标与日志上报鉴权 Token | 空 |
| `HUMON_PUBLIC_BASE_URL` | 告警卡片跳转地址（如 `https://humon.example.internal`） | `http://localhost:8000` |
| `HUMON_RETENTION_DAYS` | 指标与日志保留天数 | `7` |
| `HUMON_MAX_LOGS_PER_ASSET` | 单服务日志环形保留条数上限（保护 SQLite 体积） | `5000` |
| `HUMON_GROUP_WINDOW_SECONDS` | 同环境同类型告警分组合并窗口（秒） | `20` |

---

## 测试验证

```bash
# 后端全量测试（覆盖采集器、MySQL/Redis/拨测/JVM、日志环形存储、告警引擎与维护窗口）
PYTHONPATH=backend backend/.venv/bin/pytest -v backend/tests

# Go Agent 单元测试（覆盖多盘自动发现、关键进程监控与 Java 多行日志轮转）
cd agent && go test -v ./...

# 前端类型检查与生产构建
npm --prefix frontend run build
```

## 开源协议

本项目基于 [Apache-2.0 License](LICENSE) 开源。
