export interface UserInfo {
  id: number;
  username: string;
  display_name: string;
}

export interface StatusThresholds {
  infra_cpu_warning: number;
  infra_cpu_critical: number;
  infra_mem_warning: number;
  infra_mem_critical: number;
  infra_disk_warning: number;
  infra_disk_critical: number;
}

export const DEFAULT_STATUS_THRESHOLDS: StatusThresholds = {
  infra_cpu_warning: 70,
  infra_cpu_critical: 85,
  infra_mem_warning: 80,
  infra_mem_critical: 90,
  infra_disk_warning: 80,
  infra_disk_critical: 90,
};

export interface EnvironmentItem {
  id: number;
  code: string;
  name: string;
  region: string;
  sort_order: number;
  asset_count: number;
}

export interface MetricSnapshot {
  value: number;
  unit: string;
  collected_at: string;
}

export interface AssetItem {
  id: number;
  asset_key: string;
  env: string;
  category: "infra" | "db" | "service";
  asset_type: string;
  name: string;
  target: string;
  labels: Record<string, string>;
  collector_type: string;
  agent_version?: string;
  source: string;
  status: "healthy" | "warning" | "critical" | "down";
  has_replication?: boolean;
  heartbeat_timeout_seconds: number;
  last_seen_at: string | null;
  active_alerts: number;
  metrics: Record<string, MetricSnapshot>;
}

export interface SeriesPoint {
  ts: string;
  value: number;
  unit: string;
}

export interface AlertEventItem {
  id: number;
  rule_id?: number;
  asset_id?: number;
  rule_name: string;
  asset_name?: string;
  env?: string;
  event_type: string;
  severity: string;
  metric_name: string;
  value: number | null;
  threshold: number | null;
  message: string;
  group_key?: string;
  notify_status: string;
  notify_error?: string;
  created_at: string;
}

export interface AssetDetail extends AssetItem {
  range: string;
  diagnostics?: Record<string, string>;
  series: Record<string, SeriesPoint[]>;
  events: AlertEventItem[];
}

export interface LogEntryItem {
  id: number;
  logged_at: string;
  level: "ERROR" | "WARN" | "INFO" | "DEBUG";
  logger: string;
  source: string;
  message: string;
  stack_trace: string;
  stack_lines: number;
}

export interface AssetLogsResponse {
  asset_id: number;
  asset_key: string;
  total: number;
  counts: Record<"ERROR" | "WARN" | "INFO" | "DEBUG", number>;
  entries: LogEntryItem[];
  remote_search_ready?: boolean;
}

export interface FullLogSearchRequest {
  date?: string;
  end_date?: string;
  start_time?: string;
  end_time?: string;
  level?: string;
  keyword?: string;
  is_regex?: boolean;
  case_sensitive?: boolean;
  context_lines?: number;
  limit?: number;
  max_seconds?: number;
  order?: "desc" | "asc";
  start_offset?: number;
  scan_start_offset?: number;
  scan_end_offset?: number;
}

export interface FullLogSearchMatch {
  logged_at: string;
  level: "ERROR" | "WARN" | "INFO" | "DEBUG";
  logger: string;
  source: string;
  message: string;
  stack_trace: string;
  stack_lines: number;
  byte_offset: number;
  context_before?: string[];
  context_after?: string[];
}

export interface FullLogSearchResponse {
  execution_mode: "agent_file" | "mock";
  source_file: string;
  file_size_bytes: number;
  scan_start_offset: number;
  scan_end_offset: number;
  next_offset: number;
  completed: boolean;
  scanned_bytes: number;
  seek_used: boolean;
  duration_ms: number;
  total_matched: number;
  truncated: boolean;
  truncated_reason: string;
  command_preview: string;
  entries: FullLogSearchMatch[];
}

export interface OverviewResponse {
  range: string;
  total_assets: number;
  status_counts: Record<"healthy" | "warning" | "critical" | "down", number>;
  active_alerts: number;
  avg_cpu_pct: number;
  avg_mem_pct: number;
  avg_p95_ms: number;
  avg_error_rate_pct: number;
  categories: Record<
    "infra" | "db" | "service",
    { total: number; healthy: number; warning: number; critical: number; down: number }
  >;
  trends: {
    infra_asset: string | null;
    infra: Array<{ ts: string; cpu: number; mem?: number }>;
    service_asset: string | null;
    service: Array<{ ts: string; p95_ms: number; error_rate?: number }>;
  };
  assets: AssetItem[];
}

export interface ActiveAlertItem {
  rule_id: number;
  rule_name: string;
  asset_id: number;
  asset_key: string;
  asset_name: string;
  env: string;
  category: string;
  severity: "critical" | "warning" | "info";
  status: "firing" | "pending";
  metric_name: string;
  operator: string;
  threshold: number;
  last_value: number | null;
  consecutive_hits: number;
  for_count: number;
  fired_at: string | null;
  acked_by: string | null;
  acked_at: string | null;
  silenced_until: string | null;
}

export interface AlertRuleItem {
  id: number;
  name: string;
  severity: "critical" | "warning" | "info";
  selector: Record<string, string>;
  metric_name: string;
  operator: ">" | ">=" | "<" | "<=" | "==";
  threshold: number;
  for_count: number;
  cooldown_seconds: number;
  group_window_seconds: number;
  channel_id: number | null;
  source: string;
  is_enabled: boolean;
  updated_at: string | null;
}

export type ChannelType = "wecom" | "dingtalk" | "feishu" | "webhook";

export interface ChannelItem {
  id: number;
  name: string;
  channel_type: ChannelType;
  webhook_url?: string;
  webhook_preview: string;
  is_enabled: boolean;
  created_at: string | null;
}

export interface MaintenanceWindowItem {
  id: number;
  name: string;
  selector: Record<string, string>;
  starts_at: string;
  ends_at: string;
  reason: string;
  created_by: string;
  is_active: boolean;
  active_now: boolean;
  created_at: string | null;
}

const TOKEN_KEY = "humon.token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

let unauthorizedHandler: (() => void) | null = null;
export function onUnauthorized(cb: () => void): void {
  unauthorizedHandler = cb;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, { ...init, headers });
  if (resp.status === 401) {
    setStoredToken(null);
    unauthorizedHandler?.();
    throw new Error("Unauthorized");
  }
  if (!resp.ok) {
    const errText = await resp.text();
    let msg = errText;
    try {
      const parsed = JSON.parse(errText);
      msg = parsed.detail || errText;
    } catch {
      // keep raw text
    }
    throw new Error(msg || `HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () =>
    request<{
      status: string;
      app: string;
      collector_mode: string;
      status_thresholds?: StatusThresholds;
    }>("/api/health"),
  reloadConfig: () =>
    request<{
      status: string;
      config_path: string;
      stats: { environments: number; assets: number; rules: number };
      status_thresholds?: StatusThresholds;
    }>("/api/system/reload", { method: "POST" }),
  login: (username: string, password: string) =>
    request<{ access_token: string; user: UserInfo }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<UserInfo>("/api/auth/me"),
  changePassword: async (current_password: string, new_password: string) => {
    const res = await request<{ status: string; access_token?: string }>(
      "/api/auth/change-password",
      {
        method: "POST",
        body: JSON.stringify({ current_password, new_password }),
      }
    );
    if (res.access_token) {
      setStoredToken(res.access_token);
    }
    return res;
  },
  environments: () => request<EnvironmentItem[]>("/api/environments"),
  labels: (env: string) =>
    request<Record<string, string[]>>(`/api/labels?env=${encodeURIComponent(env)}`),
  overview: (env: string, range: string, label: string) => {
    const qs = new URLSearchParams({ env, range });
    if (label) qs.set("label", label);
    return request<OverviewResponse>(`/api/overview?${qs.toString()}`);
  },
  assets: (params: {
    env: string;
    category?: string;
    status?: string;
    label?: string;
    q?: string;
  }) => {
    const qs = new URLSearchParams({ env: params.env });
    if (params.category) qs.set("category", params.category);
    if (params.status && params.status !== "all") qs.set("status", params.status);
    if (params.label) qs.set("label", params.label);
    if (params.q) qs.set("q", params.q);
    return request<AssetItem[]>(`/api/assets?${qs.toString()}`);
  },
  assetDetail: (id: number, range: string) =>
    request<AssetDetail>(`/api/assets/${id}?range=${encodeURIComponent(range)}`),
  deleteAsset: (id: number) =>
    request<{ status: string; asset_key: string }>(`/api/assets/${id}`, { method: "DELETE" }),
  assetLogs: (
    id: number,
    params: { level?: string; q?: string; range?: string; limit?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params.level && params.level !== "all") qs.set("level", params.level);
    if (params.q) qs.set("q", params.q);
    if (params.range) qs.set("range", params.range);
    if (params.limit) qs.set("limit", String(params.limit));
    return request<AssetLogsResponse>(`/api/assets/${id}/logs?${qs.toString()}`);
  },
  searchAssetFullLogs: (
    id: number,
    payload: FullLogSearchRequest,
    signal?: AbortSignal
  ) =>
    request<FullLogSearchResponse>(`/api/assets/${id}/logs/search`, {
      method: "POST",
      body: JSON.stringify(payload),
      signal,
    }),
  simulateAnomaly: (payload: {
    asset_key: string;
    metric_name: string;
    value: number;
    duration_seconds?: number;
    clear?: boolean;
  }) =>
    request<{ status: string }>("/api/dev/simulate-anomaly", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  activeAlerts: (env: string) =>
    request<ActiveAlertItem[]>(`/api/alerts/active?env=${encodeURIComponent(env)}`),
  alertEvents: (env: string, limit = 80) =>
    request<AlertEventItem[]>(
      `/api/alerts/events?env=${encodeURIComponent(env)}&limit=${limit}`
    ),
  ackAlert: (ruleId: number, assetId: number) =>
    request<{ status: string }>(`/api/alerts/states/${ruleId}/${assetId}/ack`, { method: "POST" }),
  silenceAlert: (ruleId: number, assetId: number, minutes: number) =>
    request<{ status: string }>(`/api/alerts/states/${ruleId}/${assetId}/silence`, {
      method: "POST",
      body: JSON.stringify({ minutes }),
    }),
  rules: () => request<AlertRuleItem[]>("/api/alerts/rules"),
  createRule: (payload: Omit<AlertRuleItem, "id" | "source" | "updated_at">) =>
    request<AlertRuleItem>("/api/alerts/rules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateRule: (id: number, payload: Omit<AlertRuleItem, "id" | "source" | "updated_at">) =>
    request<AlertRuleItem>(`/api/alerts/rules/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteRule: (id: number) =>
    request<{ status: string }>(`/api/alerts/rules/${id}`, { method: "DELETE" }),
  channels: () => request<ChannelItem[]>("/api/alerts/channels"),
  createChannel: (payload: {
    name: string;
    channel_type: ChannelType;
    webhook_url: string;
    is_enabled: boolean;
  }) =>
    request<ChannelItem>("/api/alerts/channels", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteChannel: (id: number) =>
    request<{ status: string }>(`/api/alerts/channels/${id}`, { method: "DELETE" }),
  testChannel: (id: number) =>
    request<{ ok: boolean; error: string }>(`/api/alerts/channels/${id}/test`, {
      method: "POST",
    }),
  maintenanceWindows: () => request<MaintenanceWindowItem[]>("/api/alerts/maintenance"),
  createMaintenanceWindow: (payload: {
    name: string;
    selector: Record<string, string>;
    duration_minutes: number;
    reason: string;
  }) =>
    request<MaintenanceWindowItem>("/api/alerts/maintenance", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteMaintenanceWindow: (id: number) =>
    request<{ status: string }>(`/api/alerts/maintenance/${id}`, { method: "DELETE" }),
};
