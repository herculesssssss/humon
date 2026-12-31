import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  BellOff,
  Check,
  CheckCircle2,
  ChevronDown,
  Pencil,
  Plus,
  Send,
  Trash2,
  X,
} from "lucide-react";
import {
  ActiveAlertItem,
  AlertEventItem,
  AlertRuleItem,
  api,
  ChannelItem,
  ChannelType,
  MaintenanceWindowItem,
} from "../api/client";
import { Select } from "../components/Select";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";
import { getMetricLabel, METRIC_CATALOG } from "../utils/metricsMeta";

interface AlertsPageProps {
  env: string;
  onRefreshBadge: () => void;
  onSelectAsset: (assetId: number) => void;
}

type SubTab = "active" | "rules" | "maintenance" | "channels";

function selectorToText(sel: Record<string, string>): string {
  return Object.entries(sel)
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");
}

function parseSelectorText(raw: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of raw.split(",")) {
    const idx = part.indexOf("=");
    if (idx <= 0) continue;
    const k = part.slice(0, idx).trim();
    const v = part.slice(idx + 1).trim();
    if (k && v) out[k] = v;
  }
  return out;
}

function formatClockTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const AlertsPage: React.FC<AlertsPageProps> = ({
  env,
  onRefreshBadge,
  onSelectAsset,
}) => {
  const { locale, t } = useI18n();
  const [subTab, setSubTab] = useState<SubTab>("active");
  const [activeAlerts, setActiveAlerts] = useState<ActiveAlertItem[]>([]);
  const [events, setEvents] = useState<AlertEventItem[]>([]);
  const [rules, setRules] = useState<AlertRuleItem[]>([]);
  const [channels, setChannels] = useState<ChannelItem[]>([]);
  const [maintWindows, setMaintWindows] = useState<MaintenanceWindowItem[]>([]);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  // Filters on active & history tab
  const [severityFilter, setSeverityFilter] = useState("all");
  const [eventTypeFilter, setEventTypeFilter] = useState("all");
  const [silenceMenuKey, setSilenceMenuKey] = useState<string | null>(null);

  // Inline delete confirmation state
  const [confirmDeleteRuleId, setConfirmDeleteRuleId] = useState<number | null>(null);
  const [confirmDeleteChannelId, setConfirmDeleteChannelId] = useState<number | null>(null);

  // Rule drawer form state (create & edit)
  const [showRuleForm, setShowRuleForm] = useState(false);
  const [editingRuleId, setEditingRuleId] = useState<number | null>(null);
  const [editingRuleEnabled, setEditingRuleEnabled] = useState(true);
  const [ruleName, setRuleName] = useState("");
  const [ruleSeverity, setRuleSeverity] = useState<"critical" | "warning" | "info">("critical");
  const [ruleSelector, setRuleSelector] = useState("env=prod, category=infra");
  const [ruleMetric, setRuleMetric] = useState("infra.cpu.usage_pct");
  const [ruleOp, setRuleOp] = useState<">" | ">=" | "<" | "<=" | "==">(">");
  const [ruleThreshold, setRuleThreshold] = useState("85");
  const [ruleForCount, setRuleForCount] = useState("2");
  const [ruleCooldown, setRuleCooldown] = useState("300");
  const [ruleGroupWindow, setRuleGroupWindow] = useState("20");
  const [ruleChannelId, setRuleChannelId] = useState<string>("");

  // Channel form state
  const [chName, setChName] = useState("");
  const [chType, setChType] = useState<ChannelType>("wecom");
  const [chWebhook, setChWebhook] = useState("");
  const [testingId, setTestingId] = useState<number | null>(null);

  // Maintenance window form state
  const [mwName, setMwName] = useState("");
  const [mwSelector, setMwSelector] = useState("env=prod");
  const [mwDuration, setMwDuration] = useState("60");
  const [mwReason, setMwReason] = useState("");

  const loadAll = async () => {
    const [a, ev, r, c, mw] = await Promise.all([
      api.activeAlerts(env),
      api.alertEvents(env),
      api.rules(),
      api.channels(),
      api.maintenanceWindows(),
    ]);
    setActiveAlerts(a);
    setEvents(ev);
    setRules(r);
    setChannels(c);
    setMaintWindows(mw);
  };

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [env]);

  // Close silence dropdown on Escape
  useEffect(() => {
    if (!silenceMenuKey) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSilenceMenuKey(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [silenceMenuKey]);

  const filteredActive = useMemo(() => {
    if (severityFilter === "all") return activeAlerts;
    return activeAlerts.filter((a) => a.severity === severityFilter);
  }, [activeAlerts, severityFilter]);

  const filteredEvents = useMemo(() => {
    return events.filter((ev) => {
      if (severityFilter !== "all" && ev.severity !== severityFilter) return false;
      if (eventTypeFilter !== "all" && ev.event_type !== eventTypeFilter) return false;
      return true;
    });
  }, [events, severityFilter, eventTypeFilter]);

  const openCreateRule = () => {
    setEditingRuleId(null);
    setEditingRuleEnabled(true);
    setRuleName("");
    setRuleSeverity("critical");
    setRuleSelector("env=prod, category=infra");
    setRuleMetric("infra.cpu.usage_pct");
    setRuleOp(">");
    setRuleThreshold("85");
    setRuleForCount("2");
    setRuleCooldown("300");
    setRuleGroupWindow("20");
    setRuleChannelId("");
    setShowRuleForm(true);
  };

  const openEditRule = (r: AlertRuleItem) => {
    setEditingRuleId(r.id);
    setEditingRuleEnabled(r.is_enabled);
    setRuleName(r.name);
    setRuleSeverity(r.severity);
    setRuleSelector(selectorToText(r.selector));
    setRuleMetric(r.metric_name);
    setRuleOp(r.operator);
    setRuleThreshold(String(r.threshold));
    setRuleForCount(String(r.for_count));
    setRuleCooldown(String(r.cooldown_seconds));
    setRuleGroupWindow(String(r.group_window_seconds));
    setRuleChannelId(r.channel_id ? String(r.channel_id) : "");
    setShowRuleForm(true);
  };

  const handleAck = async (ruleId: number, assetId: number) => {
    await api.ackAlert(ruleId, assetId);
    await loadAll();
    onRefreshBadge();
  };

  const handleSilence = async (ruleId: number, assetId: number, minutes: number) => {
    setSilenceMenuKey(null);
    await api.silenceAlert(ruleId, assetId, minutes);
    await loadAll();
    onRefreshBadge();
  };

  const handleSaveRule = async (e: React.FormEvent) => {
    e.preventDefault();
    const payload = {
      name: ruleName.trim(),
      severity: ruleSeverity,
      selector: parseSelectorText(ruleSelector),
      metric_name: ruleMetric.trim(),
      operator: ruleOp,
      threshold: Number(ruleThreshold),
      for_count: Math.max(1, Number(ruleForCount)),
      cooldown_seconds: Math.max(10, Number(ruleCooldown)),
      group_window_seconds: Math.max(1, Number(ruleGroupWindow)),
      channel_id: ruleChannelId ? Number(ruleChannelId) : null,
      is_enabled: editingRuleId !== null ? editingRuleEnabled : true,
    };
    try {
      if (editingRuleId !== null) {
        await api.updateRule(editingRuleId, payload);
        setNotice({ ok: true, text: t("rules.updated") });
      } else {
        await api.createRule(payload);
        setNotice({ ok: true, text: t("rules.save") });
      }
      setShowRuleForm(false);
      setEditingRuleId(null);
      await loadAll();
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };

  const handleToggleRule = async (r: AlertRuleItem) => {
    await api.updateRule(r.id, {
      name: r.name,
      severity: r.severity,
      selector: r.selector,
      metric_name: r.metric_name,
      operator: r.operator,
      threshold: r.threshold,
      for_count: r.for_count,
      cooldown_seconds: r.cooldown_seconds,
      group_window_seconds: r.group_window_seconds,
      channel_id: r.channel_id,
      is_enabled: !r.is_enabled,
    });
    await loadAll();
  };

  const handleDeleteRule = async (id: number) => {
    setConfirmDeleteRuleId(null);
    await api.deleteRule(id);
    await loadAll();
  };

  const handleCreateChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createChannel({
        name: chName.trim(),
        channel_type: chType,
        webhook_url: chWebhook.trim(),
        is_enabled: true,
      });
      setChName("");
      setChWebhook("");
      await loadAll();
      setNotice({ ok: true, text: t("channels.save") });
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };

  const handleCreateMaintenance = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createMaintenanceWindow({
        name: mwName.trim(),
        selector: parseSelectorText(mwSelector),
        duration_minutes: Math.max(5, Number(mwDuration) || 60),
        reason: mwReason.trim(),
      });
      setMwName("");
      setMwReason("");
      await loadAll();
      setNotice({ ok: true, text: t("maint.create") });
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    }
  };

  const handleEndMaintenance = async (id: number) => {
    await api.deleteMaintenanceWindow(id);
    await loadAll();
  };

  const handleDeleteChannel = async (id: number) => {
    setConfirmDeleteChannelId(null);
    await api.deleteChannel(id);
    await loadAll();
  };

  const handleTestChannel = async (id: number) => {
    setTestingId(id);
    setNotice(null);
    try {
      const res = await api.testChannel(id);
      if (res.ok) {
        setNotice({ ok: true, text: t("channels.testOk") });
      } else {
        setNotice({ ok: false, text: `${t("channels.testFail")}: ${res.error}` });
      }
    } finally {
      setTestingId(null);
    }
  };

  const severityOptions = [
    { value: "critical", label: t("status.critical"), hint: "critical" },
    { value: "warning", label: t("status.warning"), hint: "warning" },
    { value: "info", label: t("status.info"), hint: "info" },
  ];

  const severityFilterOptions = [
    { value: "all", label: t("alerts.filter.allSeverity") },
    { value: "critical", label: t("status.critical") },
    { value: "warning", label: t("status.warning") },
    { value: "info", label: t("status.info") },
  ];

  const eventTypeFilterOptions = [
    { value: "all", label: t("alerts.filter.allEvents") },
    { value: "firing", label: t("status.firing") },
    { value: "resolved", label: t("status.resolved") },
    { value: "acked", label: t("status.acked") },
    { value: "silenced", label: t("status.silenced") },
  ];

  const metricPresetOptions = [
    ...METRIC_CATALOG.map((m) => ({
      value: m.name,
      label: `${locale === "zh" ? m.zh : m.en}${m.unit ? ` (${m.unit})` : ""}`,
      hint: m.name,
    })),
    { value: "__custom__", label: t("rules.metricCustom") },
  ];

  const presetValue = METRIC_CATALOG.some((m) => m.name === ruleMetric)
    ? ruleMetric
    : "__custom__";

  const operatorOptions = [
    { value: ">", label: ">" },
    { value: ">=", label: ">=" },
    { value: "<", label: "<" },
    { value: "<=", label: "<=" },
    { value: "==", label: "==" },
  ];

  const channelOptions = [
    { value: "", label: t("rules.defaultChannel") },
    ...channels.map((c) => ({ value: String(c.id), label: c.name })),
  ];

  const silenceDurations = [
    { minutes: 15, label: t("alerts.silence15m") },
    { minutes: 60, label: t("alerts.silence1h") },
    { minutes: 360, label: t("alerts.silence6h") },
    { minutes: 1440, label: t("alerts.silence24h") },
  ];

  const formatNotifyStatus = (status: string) => {
    const key = `notify.${status}`;
    const label = t(key);
    return label === key ? status : label;
  };

  return (
    <div className="space-y-6">
      {/* 页头 */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold leading-[1.25] tracking-[-0.02em] text-[#111111]">
            {t("alerts.title")}
          </h1>
          <p className="mt-1 text-[14px] text-[#525252]">{t("alerts.subtitle")}</p>
        </div>

        {notice && (
          <div
            className={`flex items-center gap-2 rounded-[6px] border px-3 py-1.5 text-[13px] ${
              notice.ok
                ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#166534]"
                : "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
            }`}
          >
            <span>{notice.text}</span>
            <button
              type="button"
              onClick={() => setNotice(null)}
              className="opacity-70 hover:opacity-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* 下划线式子页签 */}
      <div className="flex items-center justify-between border-b border-[#ededed]">
        <div className="flex items-center gap-6">
          {(["active", "rules", "maintenance", "channels"] as SubTab[]).map((tab) => {
            const selected = subTab === tab;
            return (
              <button
                key={tab}
                type="button"
                onClick={() => setSubTab(tab)}
                className={`relative flex items-center gap-2 pb-3 text-[14px] transition-colors ${
                  selected
                    ? "font-semibold text-[#111111]"
                    : "text-[#525252] hover:text-[#111111]"
                }`}
              >
                <span>{t(`alerts.tab.${tab}`)}</span>
                {tab === "active" && activeAlerts.length > 0 && (
                  <span className="rounded-full bg-[#fef2f2] px-2 py-0.5 text-xs font-medium tabular-nums text-[#b91c1c] ring-1 ring-[#fecaca]">
                    {activeAlerts.length}
                  </span>
                )}
                {tab === "rules" && (
                  <span className="text-xs font-medium tabular-nums text-[#6b7280]">
                    {rules.length}
                  </span>
                )}
                {tab === "maintenance" && maintWindows.length > 0 && (
                  <span className="rounded-full bg-[#fffbeb] px-2 py-0.5 text-xs font-medium tabular-nums text-[#b45309] ring-1 ring-[#fde68a]">
                    {maintWindows.length}
                  </span>
                )}
                {selected && (
                  <span className="absolute inset-x-0 -bottom-px h-[2px] bg-[#111111]" />
                )}
              </button>
            );
          })}
        </div>

        {subTab === "rules" && (
          <button
            type="button"
            onClick={openCreateRule}
            className="mb-2 inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[6px] bg-[#3ecf8e] px-3 text-[13px] font-medium text-[#111111] transition-colors hover:bg-[#24b47e]"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("rules.create")}
          </button>
        )}
      </div>

      {/* Tab 1: 活跃告警 + 历史审计 */}
      {subTab === "active" && (
        <div className="space-y-5">
          {/* 严重度与事件类型筛选条 */}
          <div className="flex flex-wrap items-center gap-2.5">
            <Select
              ariaLabel="severity-filter"
              value={severityFilter}
              onChange={setSeverityFilter}
              options={severityFilterOptions}
              className="w-36"
            />
            <Select
              ariaLabel="event-type-filter"
              value={eventTypeFilter}
              onChange={setEventTypeFilter}
              options={eventTypeFilterOptions}
              className="w-36"
            />
          </div>

          <div className="overflow-visible rounded-[12px] border border-[#dfdfdf] bg-white">
            <div className="flex items-center justify-between border-b border-[#ededed] px-5 py-3.5">
              <h2 className="text-[15px] font-semibold text-[#111111]">
                {t("alerts.activeTitle")}
              </h2>
              <span className="text-xs font-medium tabular-nums text-[#6b7280]">
                {filteredActive.length}
              </span>
            </div>
            {filteredActive.length === 0 ? (
              <div className="flex items-center justify-center gap-2 px-5 py-10 text-[13px] text-[#525252]">
                <CheckCircle2 className="h-4 w-4 text-[#16a34a]" />
                <span>{t("alerts.noActive")}</span>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead className="border-b border-[#ededed] bg-[#fafafa] text-xs text-[#525252]">
                    <tr className="whitespace-nowrap">
                      <th className="px-5 py-2.5 font-medium">{t("alerts.col.rule")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.asset")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("assets.col.status")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.metric")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.hits")}</th>
                      <th className="px-5 py-2.5 font-medium">{t("alerts.col.actions")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#ededed]">
                    {filteredActive.map((a) => {
                      const rowKey = `${a.rule_id}-${a.asset_id}`;
                      const menuOpen = silenceMenuKey === rowKey;
                      return (
                        <tr key={rowKey} className="hover:bg-[#fafafa]">
                          <td className="px-5 py-3">
                            <div className="text-[14px] font-medium text-[#111111]">
                              {a.rule_name}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5">
                              <StatusBadge status={a.severity} />
                              {a.acked_by && (
                                <span className="text-xs text-[#1e40af]">
                                  {t("status.acked")}: {a.acked_by}
                                </span>
                              )}
                              {a.silenced_until && (
                                <span className="text-xs text-[#525252]">
                                  {t("alerts.silencedUntil")} {formatClockTime(a.silenced_until)}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <button
                              type="button"
                              onClick={() => onSelectAsset(a.asset_id)}
                              className="group inline-flex items-center gap-1 text-left font-medium text-[#111111] underline-offset-2 hover:underline"
                            >
                              <span>{a.asset_name}</span>
                              <ArrowUpRight className="h-3.5 w-3.5 text-[#6b7280] transition-colors group-hover:text-[#111111]" />
                            </button>
                            <div className="mt-0.5 text-xs text-[#6b7280]">{a.env}</div>
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge status={a.status} />
                          </td>
                          <td className="px-4 py-3 tabular-nums text-[#111111]">
                            <div className="text-xs font-medium text-[#262626]">
                              {getMetricLabel(a.metric_name, locale)}
                            </div>
                            <div className="mt-0.5 font-mono text-xs text-[#92400e]">
                              {a.last_value?.toFixed(2)} ({a.operator} {a.threshold})
                            </div>
                          </td>
                          <td className="px-4 py-3 font-medium tabular-nums text-[#525252]">
                            {a.consecutive_hits}/{a.for_count}
                          </td>
                          <td className="px-5 py-3">
                            <div className="flex items-center gap-2 whitespace-nowrap">
                              <button
                                type="button"
                                onClick={() => handleAck(a.rule_id, a.asset_id)}
                                className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
                              >
                                <Check className="h-3.5 w-3.5 text-[#16a34a]" />
                                {t("alerts.ack")}
                              </button>

                              {/* 多档静默时长选择 */}
                              <div className="relative">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setSilenceMenuKey(menuOpen ? null : rowKey)
                                  }
                                  className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-xs font-medium text-[#525252] transition-colors hover:border-[#c7c7c7] hover:text-[#111111]"
                                >
                                  <BellOff className="h-3.5 w-3.5" />
                                  <span>{t("alerts.silence")}</span>
                                  <ChevronDown className="h-3 w-3" />
                                </button>

                                {menuOpen && (
                                  <div className="absolute right-0 z-30 mt-1 w-28 rounded-[8px] border border-[#dfdfdf] bg-white p-1 shadow-level-2">
                                    {silenceDurations.map((opt) => (
                                      <button
                                        key={opt.minutes}
                                        type="button"
                                        onClick={() =>
                                          handleSilence(a.rule_id, a.asset_id, opt.minutes)
                                        }
                                        className="block w-full rounded-[5px] px-2.5 py-1.5 text-left text-xs text-[#262626] hover:bg-[#fafafa] hover:text-[#111111]"
                                      >
                                        {opt.label}
                                      </button>
                                    ))}
                                  </div>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 历史事件审计 */}
          <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
            <div className="flex items-center justify-between border-b border-[#ededed] px-5 py-3.5">
              <h2 className="text-[15px] font-semibold text-[#111111]">
                {t("alerts.historyTitle")}
              </h2>
              <span className="text-xs font-medium tabular-nums text-[#6b7280]">
                {filteredEvents.length}
              </span>
            </div>
            {filteredEvents.length === 0 ? (
              <div className="px-5 py-10 text-center text-[13px] text-[#6b7280]">
                {t("alerts.noEvents")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead className="border-b border-[#ededed] bg-[#fafafa] text-xs text-[#525252]">
                    <tr className="whitespace-nowrap">
                      <th className="px-5 py-2.5 font-medium">{t("assets.col.status")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.rule")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.asset")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.metric")}</th>
                      <th className="px-4 py-2.5 font-medium">{t("alerts.col.notify")}</th>
                      <th className="px-5 py-2.5 font-medium">{t("alerts.col.time")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#ededed]">
                    {filteredEvents.map((ev) => (
                      <tr key={ev.id} className="hover:bg-[#fafafa]">
                        <td className="px-5 py-2.5">
                          <StatusBadge status={ev.event_type} />
                        </td>
                        <td className="px-4 py-2.5 font-medium text-[#111111]">{ev.rule_name}</td>
                        <td className="px-4 py-2.5">
                          {ev.asset_id ? (
                            <button
                              type="button"
                              onClick={() => onSelectAsset(ev.asset_id!)}
                              className="inline-flex items-center gap-1 text-[#262626] underline-offset-2 hover:text-[#111111] hover:underline"
                            >
                              <span>
                                {ev.asset_name} ({ev.env})
                              </span>
                              <ArrowUpRight className="h-3 w-3 text-[#6b7280]" />
                            </button>
                          ) : (
                            <span className="text-[#525252]">
                              {ev.asset_name} ({ev.env})
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-[#525252]">{ev.message}</td>
                        <td className="px-4 py-2.5 text-xs">
                          <div className="flex items-center gap-1 font-medium">
                            <span
                              className={
                                ev.notify_status === "sent"
                                  ? "text-[#166534]"
                                  : ev.notify_status === "failed"
                                  ? "text-[#b91c1c]"
                                  : "text-[#6b7280]"
                              }
                            >
                              {formatNotifyStatus(ev.notify_status)}
                            </span>
                            {ev.notify_status === "failed" && ev.notify_error && (
                              <span title={ev.notify_error} className="text-[#b91c1c]">
                                <AlertCircle className="h-3.5 w-3.5" />
                              </span>
                            )}
                          </div>
                          {ev.notify_status === "failed" && ev.notify_error && (
                            <div
                              title={ev.notify_error}
                              className="mt-0.5 max-w-[200px] truncate text-[11px] text-[#b91c1c]"
                            >
                              {ev.notify_error}
                            </div>
                          )}
                        </td>
                        <td className="px-5 py-2.5 text-xs tabular-nums text-[#6b7280]">
                          {new Date(ev.created_at).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Tab 2: 阈值规则 */}
      {subTab === "rules" && (
        <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="border-b border-[#ededed] bg-[#fafafa] text-xs text-[#525252]">
                <tr className="whitespace-nowrap">
                  <th className="px-5 py-2.5 font-medium">{t("rules.name")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.selector")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.metric")}</th>
                  <th className="px-4 py-2.5 font-medium">
                    {t("rules.forCount")} / {t("rules.cooldown")}
                  </th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.enabled")}</th>
                  <th className="px-5 py-2.5 font-medium">{t("alerts.col.actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ededed]">
                {rules.map((r) => (
                  <tr key={r.id} className="hover:bg-[#fafafa]">
                    <td className="px-5 py-3">
                      <div className="text-[14px] font-medium text-[#111111]">{r.name}</div>
                      <div className="mt-1">
                        <StatusBadge status={r.severity} />
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-[#525252]">
                      {selectorToText(r.selector) || "*"}
                    </td>
                    <td className="px-4 py-3">
                      <div className="text-xs font-medium text-[#262626]">
                        {getMetricLabel(r.metric_name, locale)}
                      </div>
                      <code className="mt-0.5 inline-block rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 font-mono text-xs text-[#111111]">
                        {r.metric_name} {r.operator} {r.threshold}
                      </code>
                    </td>
                    <td className="px-4 py-3 font-medium tabular-nums text-[#525252]">
                      {r.for_count}x / {r.cooldown_seconds}s
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        role="switch"
                        aria-checked={r.is_enabled}
                        onClick={() => handleToggleRule(r)}
                        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors ${
                          r.is_enabled
                            ? "border-[#24b47e] bg-[#3ecf8e]"
                            : "border-[#dfdfdf] bg-[#e5e5e5]"
                        }`}
                      >
                        <span
                          className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-level-1 transition-transform ${
                            r.is_enabled ? "translate-x-4" : "translate-x-0.5"
                          }`}
                        />
                      </button>
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex items-center gap-1 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => openEditRule(r)}
                          className="rounded-[6px] p-1.5 text-[#525252] transition-colors hover:bg-[#efefef] hover:text-[#111111]"
                          title={t("rules.edit")}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>

                        {confirmDeleteRuleId === r.id ? (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => handleDeleteRule(r.id)}
                              className="rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-2 py-1 text-xs font-medium text-[#b91c1c] hover:bg-[#fee2e2]"
                            >
                              {t("rules.confirmDelete")}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteRuleId(null)}
                              className="rounded-[6px] p-1 text-[#6b7280] hover:bg-[#efefef]"
                              aria-label={t("rules.cancel")}
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteRuleId(r.id)}
                            className="rounded-[6px] p-1.5 text-[#6b7280] transition-colors hover:bg-[#fef2f2] hover:text-[#b91c1c]"
                            title={t("rules.delete")}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 3: 发版维护窗口 */}
      {subTab === "maintenance" && (
        <div className="space-y-5">
          <form
            onSubmit={handleCreateMaintenance}
            className="grid grid-cols-1 gap-3 rounded-[12px] border border-[#dfdfdf] bg-[#fafafa] p-5 sm:grid-cols-12"
          >
            <div className="sm:col-span-3">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("maint.name")}
              </label>
              <input
                required
                placeholder="e.g. Prod Release v2.5"
                value={mwName}
                onChange={(e) => setMwName(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div className="sm:col-span-3">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("maint.selector")}
              </label>
              <input
                value={mwSelector}
                onChange={(e) => setMwSelector(e.target.value)}
                placeholder="env=prod, category=service"
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 font-mono text-xs text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("maint.duration")}
              </label>
              <Select
                size="md"
                value={mwDuration}
                onChange={setMwDuration}
                options={[
                  { value: "30", label: locale === "zh" ? "30 分钟" : "30 min" },
                  { value: "60", label: locale === "zh" ? "1 小时" : "1 hour" },
                  { value: "120", label: locale === "zh" ? "2 小时" : "2 hours" },
                  { value: "240", label: locale === "zh" ? "4 小时" : "4 hours" },
                ]}
                className="w-full"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("maint.reason")}
              </label>
              <input
                value={mwReason}
                onChange={(e) => setMwReason(e.target.value)}
                placeholder="发版/割接"
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div className="flex items-end sm:col-span-2">
              <button
                type="submit"
                className="inline-flex h-9 w-full shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[6px] bg-[#3ecf8e] px-3 text-[13px] font-medium text-[#111111] transition-colors hover:bg-[#24b47e]"
              >
                <BellOff className="h-3.5 w-3.5" />
                {t("maint.create")}
              </button>
            </div>
          </form>

          <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
            {maintWindows.length === 0 ? (
              <div className="px-5 py-10 text-center text-[13px] text-[#525252]">
                {t("maint.empty")}
              </div>
            ) : (
              <div className="divide-y divide-[#ededed]">
                {maintWindows.map((w) => (
                  <div
                    key={w.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-[13px]"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-[#111111]">{w.name}</span>
                        <span className="rounded-[4px] border border-[#fde68a] bg-[#fffbeb] px-2 py-0.5 text-xs font-medium tabular-nums text-[#b45309]">
                          {t("maint.until")} {formatClockTime(w.ends_at)}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[#6b7280]">
                        <code className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-1.5 py-0.5 font-mono text-[#262626]">
                          {selectorToText(w.selector) || "*"}
                        </code>
                        {w.reason && <span>{w.reason}</span>}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleEndMaintenance(w.id)}
                      className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-xs font-medium text-[#111111] transition-colors hover:border-[#b91c1c] hover:text-[#b91c1c]"
                    >
                      <X className="h-3.5 w-3.5" />
                      {t("maint.end")}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Tab 4: 多渠道通知 */}
      {subTab === "channels" && (
        <div className="space-y-5">
          <form
            onSubmit={handleCreateChannel}
            className="grid grid-cols-1 gap-3 rounded-[12px] border border-[#dfdfdf] bg-[#fafafa] p-5 sm:grid-cols-12"
          >
            <div className="sm:col-span-3">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("channels.name")}
              </label>
              <input
                required
                placeholder="e.g. SRE On-Call Group"
                value={chName}
                onChange={(e) => setChName(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("channels.type")}
              </label>
              <Select
                size="md"
                value={chType}
                onChange={(v) => setChType(v as ChannelType)}
                options={[
                  { value: "wecom", label: t("channels.type.wecom") },
                  { value: "dingtalk", label: t("channels.type.dingtalk") },
                  { value: "feishu", label: t("channels.type.feishu") },
                  { value: "webhook", label: t("channels.type.webhook") },
                ]}
                className="w-full"
              />
            </div>
            <div className="sm:col-span-5">
              <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                {t("channels.webhook")}
              </label>
              <input
                required
                placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
                value={chWebhook}
                onChange={(e) => setChWebhook(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div className="flex items-end sm:col-span-2">
              <button
                type="submit"
                className="inline-flex h-9 w-full shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[6px] bg-[#3ecf8e] px-3 text-[13px] font-medium text-[#111111] transition-colors hover:bg-[#24b47e]"
              >
                <Plus className="h-4 w-4" />
                {t("channels.save")}
              </button>
            </div>
          </form>

          <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
            {channels.length === 0 ? (
              <div className="px-5 py-10 text-center text-[13px] text-[#525252]">
                {t("channels.empty")}
              </div>
            ) : (
              <div className="divide-y divide-[#ededed]">
                {channels.map((ch) => (
                  <div
                    key={ch.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-[13px]"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-[#111111]">{ch.name}</span>
                        <span className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-1.5 py-0.5 text-[11px] font-medium text-[#525252]">
                          {t(`channels.type.${ch.channel_type}`)}
                        </span>
                      </div>
                      <div className="mt-0.5 text-xs text-[#6b7280]">{ch.webhook_preview}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={testingId === ch.id}
                        onClick={() => handleTestChannel(ch.id)}
                        className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] font-medium text-[#111111] transition-colors hover:border-[#111111] disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5 text-[#16a34a]" />
                        {testingId === ch.id ? t("channels.testing") : t("channels.test")}
                      </button>

                      {confirmDeleteChannelId === ch.id ? (
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => handleDeleteChannel(ch.id)}
                            className="rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-2.5 py-1 text-xs font-medium text-[#b91c1c] hover:bg-[#fee2e2]"
                          >
                            {t("rules.confirmDelete")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteChannelId(null)}
                            className="rounded-[6px] p-1 text-[#6b7280] hover:bg-[#efefef]"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteChannelId(ch.id)}
                          className="rounded-[6px] p-1.5 text-[#6b7280] transition-colors hover:bg-[#fef2f2] hover:text-[#b91c1c]"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 声明式配置参考块 */}
          <div className="overflow-hidden rounded-[8px] border border-[#dfdfdf] bg-[#1c1c1c] text-white">
            <div className="flex items-center justify-between border-b border-[#2e2e2e] px-4 py-2.5 text-xs text-[#b2b2b2]">
              <span className="font-mono">config.yaml</span>
              <span>
                {locale === "zh" ? "支持声明式渠道配置" : "Declarative config supported"}
              </span>
            </div>
            <pre className="whitespace-pre-wrap break-words overflow-x-hidden p-4 font-mono text-[13px] leading-relaxed text-[#e5e5e5] [overflow-wrap:anywhere]">
{`channels:
  - name: "SRE On-Call"
    type: wecom
    webhook_url: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"`}
            </pre>
          </div>
        </div>
      )}

      {/* 新建 / 编辑阈值规则滑出抽屉 */}
      {showRuleForm && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-[#111111]/25 backdrop-blur-[1px]"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowRuleForm(false);
          }}
        >
          <div className="flex h-full w-full max-w-md flex-col border-l border-[#dfdfdf] bg-white shadow-level-3">
            <div className="flex items-center justify-between border-b border-[#ededed] px-5 py-4">
              <h3 className="text-[16px] font-semibold text-[#111111]">
                {editingRuleId !== null ? t("rules.edit") : t("rules.create")}
              </h3>
              <button
                type="button"
                onClick={() => setShowRuleForm(false)}
                className="rounded-[6px] p-1 text-[#525252] hover:bg-[#fafafa] hover:text-[#111111]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSaveRule} className="flex flex-1 flex-col overflow-y-auto">
              <div className="flex-1 space-y-4 p-5">
                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.name")}
                  </label>
                  <input
                    required
                    value={ruleName}
                    onChange={(e) => setRuleName(e.target.value)}
                    placeholder="e.g. High CPU Usage (Prod)"
                    className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.severity")}
                  </label>
                  <Select
                    size="md"
                    value={ruleSeverity}
                    onChange={(v) => setRuleSeverity(v as "critical" | "warning" | "info")}
                    options={severityOptions}
                    className="w-full"
                  />
                </div>

                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.selector")}
                  </label>
                  <input
                    value={ruleSelector}
                    onChange={(e) => setRuleSelector(e.target.value)}
                    className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 font-mono text-xs text-[#111111] focus:border-[#111111] focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.metricPreset")}
                  </label>
                  <Select
                    size="md"
                    value={presetValue}
                    onChange={(val) => {
                      if (val !== "__custom__") {
                        setRuleMetric(val);
                        const meta = METRIC_CATALOG.find((m) => m.name === val);
                        if (meta?.threshold !== undefined && editingRuleId === null) {
                          setRuleThreshold(String(meta.threshold));
                        }
                      }
                    }}
                    options={metricPresetOptions}
                    className="w-full"
                  />
                </div>

                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.metric")}
                  </label>
                  <input
                    required
                    value={ruleMetric}
                    onChange={(e) => setRuleMetric(e.target.value)}
                    className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 font-mono text-xs text-[#111111] focus:border-[#111111] focus:outline-none"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                      {t("rules.operator")}
                    </label>
                    <Select
                      size="md"
                      mono
                      value={ruleOp}
                      onChange={(v) => setRuleOp(v as ">" | ">=" | "<" | "<=" | "==")}
                      options={operatorOptions}
                      className="w-full"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                      {t("rules.threshold")}
                    </label>
                    <input
                      type="number"
                      step="any"
                      required
                      value={ruleThreshold}
                      onChange={(e) => setRuleThreshold(e.target.value)}
                      className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] tabular-nums text-[#111111] focus:border-[#111111] focus:outline-none"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                      {t("rules.forCount")}
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={ruleForCount}
                      onChange={(e) => setRuleForCount(e.target.value)}
                      className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-[13px] tabular-nums text-[#111111] focus:border-[#111111] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                      {t("rules.cooldown")}
                    </label>
                    <input
                      type="number"
                      min={10}
                      value={ruleCooldown}
                      onChange={(e) => setRuleCooldown(e.target.value)}
                      className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-[13px] tabular-nums text-[#111111] focus:border-[#111111] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                      {t("rules.groupWindow")}
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={ruleGroupWindow}
                      onChange={(e) => setRuleGroupWindow(e.target.value)}
                      className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-[13px] tabular-nums text-[#111111] focus:border-[#111111] focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 block text-[13px] font-medium text-[#262626]">
                    {t("rules.channel")}
                  </label>
                  <Select
                    size="md"
                    value={ruleChannelId}
                    onChange={setRuleChannelId}
                    options={channelOptions}
                    className="w-full"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-[#ededed] bg-[#fafafa] px-5 py-3.5">
                <button
                  type="button"
                  onClick={() => setShowRuleForm(false)}
                  className="h-9 rounded-[6px] border border-[#dfdfdf] bg-white px-4 text-[13px] font-medium text-[#111111] transition-colors hover:border-[#c7c7c7]"
                >
                  {t("rules.cancel")}
                </button>
                <button
                  type="submit"
                  className="h-9 rounded-[6px] bg-[#3ecf8e] px-4 text-[13px] font-medium text-[#111111] transition-colors hover:bg-[#24b47e]"
                >
                  {t("rules.save")}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
