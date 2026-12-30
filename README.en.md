<div align="center">
  <img src="docs/assets/logo.svg" alt="Humon Logo" width="76" height="76" />
  <h1>Humon</h1>
  <p><strong>Lightweight Full-Stack Ops Monitoring & Service Log Workbench</strong></p>
  <p>
    Single-Container Server · Zero-Dependency Go Agent · Infra / MySQL / Redis / Probes / Java Logs · Multi-Channel Alerts
  </p>

  <p>
    <a href="README.md">简体中文</a> ·
    <a href="README.en.md"><strong>English</strong></a> ·
    <a href="#quick-start">Quick Start</a> ·
    <a href="#capabilities">Capabilities</a> ·
    <a href="#declarative-configyaml">Config Reference</a> ·
    <a href="#deploying-humon-agent">Agent Setup</a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/License-Apache_2.0-111111?style=flat-square" alt="Apache-2.0 License" />
    <img src="https://img.shields.io/badge/Backend-FastAPI_%7C_Python_3.12-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Agent-Go_1.22%2B-00ADD8?style=flat-square&logo=go&logoColor=white" alt="Go Agent" />
    <img src="https://img.shields.io/badge/Frontend-React_%7C_TypeScript_%7C_Tailwind-111111?style=flat-square&logo=react&logoColor=61DAFB" alt="React" />
    <img src="https://img.shields.io/badge/Storage-SQLite_WAL_%2B_VictoriaMetrics-3ECF8E?style=flat-square&logo=sqlite&logoColor=111111" alt="SQLite + VictoriaMetrics" />
    <img src="https://img.shields.io/badge/Deploy-Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  </p>
</div>

<br />

<div align="center">
  <img src="docs/screenshots/overview.png" alt="Humon Overview Workbench" width="100%" />
</div>

---

## Why Humon?

**Humon** brings the proven primitives of enterprise observability platforms (`Asset + Labels`, Alertmanager-style debouncing & grouping, Config-as-Code, and multi-line log troubleshooting) into a single container and a ~6.5 MB static Go binary—designed for small-to-medium teams and private intranets that want production reliability without maintaining five separate monitoring clusters.

## Interface Showcase

> All UI screenshots are captured at native 2× Retina resolution (`2880×1800`) and rendered full-width for sharp legibility.

<details open>
  <summary><strong>Infrastructure & Multi-Disk</strong> — Auto-discovered system (<code>/</code>) & data (<code>/data</code>) mounts, Inode %, Disk IO, and watched processes</summary>
  <br />
  <img src="docs/screenshots/infra-disks.png" alt="Infrastructure & Multi-Disk" width="100%" />
</details>

<br />

<details open>
  <summary><strong>Databases & Middleware</strong> — Unified fleet table, cache hit ratio, MySQL replication health & InnoDB lock waits</summary>
  <br />
  <img src="docs/screenshots/databases.png" alt="Databases & MySQL Metrics" width="100%" />
</details>

<br />

<details open>
  <summary><strong>Service Logs Terminal</strong> — Full-level filters, keyword search, collapsible Java multi-line stack traces & one-click copy</summary>
  <br />
  <img src="docs/screenshots/service-logs.png" alt="Java Service Logs & Stack Traces" width="100%" />
</details>

<br />

<details open>
  <summary><strong>Alert Center & Maintenance Windows</strong> — Label-selector rules, deployment silences, WeCom / DingTalk / Feishu / Webhook</summary>
  <br />
  <img src="docs/screenshots/alerts.png" alt="Alert Center & Maintenance Windows" width="100%" />
</details>

---

## Capabilities

- **Infrastructure (Push + Pull)**: Zero-dependency Go `humon-agent` (CPU, Memory, Multi-disk system/data partitions, Inode %, Linux Disk IO util%/IOPS, Network, Load, Critical Process Watch `--watch-procs`, heartbeat watchdog) + Prometheus `node_exporter` Pull.
- **Databases & Middleware**:
  - **MySQL** (`mysql` direct read-only Pull & `mysqld_exporter` Pull): connections, running threads, QPS/TPS, slow queries, InnoDB buffer pool hit ratio, row lock waits & deadlocks, and MySQL 5.7/8.0+ replication IO/SQL health, lag, and error diagnostics.
  - **Redis** (`redis` direct zero-dependency RESP Pull): memory usage %, fragmentation ratio, cache hit ratio, ops/sec, blocked clients, and replica link status.
- **Services, Probes & Java Logs**:
  - **HTTP/TCP Blackbox Probes**: rolling P50/P95 latency, error rate, HTTP status code, and **HTTPS SSL certificate expiry days**.
  - **Spring Boot Actuator**: scrapes `/actuator/prometheus` for JVM heap %, GC pause time, live threads, and HTTP throughput/5xx rates.
  - **Local Service Log Tailer**: `humon-agent` tails host log files (handling `logrotate` & `copytruncate`), automatically merges **Java multi-line stack traces**, and pushes to SQLite with per-asset ring-buffer protection.
- **Hybrid Storage (SQLite WAL + VictoriaMetrics)**: Metadata, alert states, ring-buffered logs, and an `O(1)` latest-metrics snapshot table live in SQLite WAL, while high-compression time-series history plugs directly into **VictoriaMetrics** (`HUMON_METRIC_STORE=victoriametrics`, 30d+ retention in Docker Compose) or falls back to zero-dependency SQLite for local development.
- **Alerting & Ops Workflow**: Debounce (`for_count`), cooldown, grouped notifications, recovery notices with asset deep links, **Maintenance Windows**, **WeCom / DingTalk / Feishu / Generic Webhook**, online `config.yaml` hot-reload (`⌘K` or runtime badge), login rate limiting, in-app password change, and bilingual UI (`中文` / `EN`).

---

## Architecture

<!-- ARCHITECTURE_SYNC: Update docs/assets/architecture.svg and docs/assets/architecture-en.svg whenever collectors, core server modules, storage, or notification channels change. -->
<div align="center">
  <img src="docs/assets/architecture-en.svg" alt="Humon System Architecture" width="100%" />
</div>

---

## Quick Start

```bash
git clone https://github.com/herculesssssss/humon.git
cd humon

cp .env.example .env
# Update HUMON_JWT_SECRET and HUMON_AGENT_TOKEN in .env
docker compose up -d --build
```

Open `http://localhost:8000` (if `HUMON_ADMIN_PASSWORD` is left blank, check `docker compose logs humon` for the generated initial password).

---

## Deploying `humon-agent`

Cross-compile a static Linux binary (`cd agent && make build-linux-amd64`), then use the built-in **Connect Agent** modal in the Humon sidebar to generate a ready-to-paste `systemd` unit with `/etc/humon-agent.env`, `--watch-procs`, and `--log-sources`.

## Declarative `config.yaml`

Copy [config.example.yaml](config.example.yaml) to `config.yaml` (gitignored). Supports `${ENV_VAR}` and `${ENV_VAR:-default}` interpolation so database and webhook secrets are never stored in SQLite or committed to Git. Click the top-left runtime pill (or press `⌘K` → `Reload config.yaml`) to hot-reload without restarting.

## License

Licensed under the [Apache-2.0 License](LICENSE).
