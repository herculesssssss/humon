import React, { useEffect, useState } from "react";
import { BellOff, Check, Plus, Send, Trash2 } from "lucide-react";
import {
  ActiveAlertItem,
  AlertEventItem,
  AlertRuleItem,
  api,
  ChannelItem,
} from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";

interface AlertsPageProps {
  env: string;
  onRefreshBadge: () => void;
}

type SubTab = "active" | "rules" | "channels";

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

export const AlertsPage: React.FC<AlertsPageProps> = ({ env, onRefreshBadge }) => {
  const { t } = useI18n();
  const [subTab, setSubTab] = useState<SubTab>("active");
  const [activeAlerts, setActiveAlerts] = useState<ActiveAlertItem[]>([]);
  const [events, setEvents] = useState<AlertEventItem[]>([]);
  const [rules, setRules] = useState<AlertRuleItem[]>([]);
  const [channels, setChannels] = useState<ChannelItem[]>([]);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  // Rule form state
  const [showRuleForm, setShowRuleForm] = useState(false);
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
  const [chWebhook, setChWebhook] = useState("");
  const [testingId, setTestingId] = useState<number | null>(null);

  const loadAll = async () => {
    const [a, ev, r, c] = await Promise.all([
      api.activeAlerts(env),
      api.alertEvents(env),
      api.rules(),
      api.channels(),
    ]);
    setActiveAlerts(a);
    setEvents(ev);
    setRules(r);
    setChannels(c);
  };

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [env]);

  const handleAck = async (ruleId: number, assetId: number) => {
    await api.ackAlert(ruleId, assetId);
    await loadAll();
    onRefreshBadge();
  };

  const handleSilence = async (ruleId: number, assetId: number) => {
    await api.silenceAlert(ruleId, assetId, 60);
    await loadAll();
    onRefreshBadge();
  };

  const handleCreateRule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createRule({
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
        is_enabled: true,
      });
      setRuleName("");
      setShowRuleForm(false);
      await loadAll();
      setNotice({ ok: true, text: t("rules.save") });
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
    await api.deleteRule(id);
    await loadAll();
  };

  const handleCreateChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createChannel({
        name: chName.trim(),
        channel_type: "wecom",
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

  return (
    <div className="space-y-4">
      {/* 子页签 */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#232C3D] pb-3">
        <div className="flex items-center gap-2">
          {(["active", "rules", "channels"] as SubTab[]).map((tab) => (
            <button
              key={tab}
              onClick={() => setSubTab(tab)}
              className={`rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                subTab === tab
                  ? "bg-[#181F2C] text-[#38BDF8] ring-1 ring-[#38BDF8]/40"
                  : "text-[#8B949E] hover:bg-[#121721] hover:text-[#E6EDF3]"
              }`}
            >
              {t(`alerts.tab.${tab}`)}
              {tab === "active" && activeAlerts.length > 0 && (
                <span className="ml-1.5 rounded bg-[#EF4444]/20 px-1.5 py-0.5 font-mono text-[10px] text-[#EF4444]">
                  {activeAlerts.length}
                </span>
              )}
            </button>
          ))}
        </div>
        {notice && (
          <div
            className={`rounded border px-3 py-1 text-xs ${
              notice.ok
                ? "border-[#22C55E]/40 bg-[#22C55E]/10 text-[#22C55E]"
                : "border-[#EF4444]/40 bg-[#EF4444]/10 text-[#EF4444]"
            }`}
          >
            {notice.text}
          </div>
        )}
      </div>

      {/* Tab 1: 活跃告警 + 历史审计 */}
      {subTab === "active" && (
        <div className="space-y-5">
          <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
            <div className="border-b border-[#232C3D] px-4 py-3 text-sm font-medium text-[#E6EDF3]">
              {t("alerts.activeTitle")}
            </div>
            {activeAlerts.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-[#22C55E]">
                {t("alerts.noActive")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#181F2C] text-[#8B949E]">
                    <tr className="whitespace-nowrap">
                      <th className="px-3 py-2.5 font-medium">{t("alerts.col.rule")}</th>
                      <th className="px-3 py-2.5 font-medium">{t("alerts.col.asset")}</th>
                      <th className="px-3 py-2.5 font-medium">{t("assets.col.status")}</th>
                      <th className="px-3 py-2.5 font-medium">{t("alerts.col.metric")}</th>
                      <th className="px-3 py-2.5 font-medium">{t("alerts.col.hits")}</th>
                      <th className="px-3 py-2.5 font-medium">{t("alerts.col.actions")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232C3D]">
                    {activeAlerts.map((a) => (
                      <tr key={`${a.rule_id}-${a.asset_id}`} className="hover:bg-[#181F2C]">
                        <td className="px-4 py-2.5">
                          <div className="font-medium text-[#E6EDF3]">{a.rule_name}</div>
                          <div className="mt-0.5 flex items-center gap-1.5">
                            <StatusBadge status={a.severity} />
                            {a.acked_by && (
                              <span className="text-[11px] text-[#38BDF8]">
                                {t("status.acked")}: {a.acked_by}
                              </span>
                            )}
                            {a.silenced_until && (
                              <span className="text-[11px] text-[#8B949E]">
                                {t("status.silenced")}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="text-[#E6EDF3]">{a.asset_name}</div>
                          <div className="font-mono text-[11px] text-[#64748B]">{a.env}</div>
                        </td>
                        <td className="px-4 py-2.5">
                          <StatusBadge status={a.status} />
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          <div>{a.metric_name}</div>
                          <div className="text-[11px] text-[#F59E0B]">
                            {a.last_value?.toFixed(2)} ({a.operator} {a.threshold})
                          </div>
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#8B949E]">
                          {a.consecutive_hits}/{a.for_count}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="flex items-center gap-2 whitespace-nowrap">
                            <button
                              onClick={() => handleAck(a.rule_id, a.asset_id)}
                              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1 text-[11px] text-[#E6EDF3] hover:border-[#38BDF8]"
                            >
                              <Check className="h-3 w-3 text-[#38BDF8]" />
                              {t("alerts.ack")}
                            </button>
                            <button
                              onClick={() => handleSilence(a.rule_id, a.asset_id)}
                              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1 text-[11px] text-[#8B949E] hover:text-[#E6EDF3]"
                            >
                              <BellOff className="h-3 w-3" />
                              {t("alerts.silence1h")}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 历史事件审计 */}
          <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
            <div className="border-b border-[#232C3D] px-4 py-3 text-sm font-medium text-[#E6EDF3]">
              {t("alerts.historyTitle")}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#181F2C] text-[#8B949E]">
                  <tr className="whitespace-nowrap">
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.status")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("alerts.col.rule")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("alerts.col.asset")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("alerts.col.metric")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("alerts.col.notify")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("alerts.col.time")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#232C3D]">
                  {events.map((ev) => (
                    <tr key={ev.id} className="hover:bg-[#181F2C]">
                      <td className="px-4 py-2">
                        <StatusBadge status={ev.event_type} />
                      </td>
                      <td className="px-4 py-2 text-[#E6EDF3]">{ev.rule_name}</td>
                      <td className="px-4 py-2 font-mono text-[#8B949E]">
                        {ev.asset_name} ({ev.env})
                      </td>
                      <td className="px-4 py-2 font-mono text-[#8B949E]">{ev.message}</td>
                      <td className="px-4 py-2 font-mono text-[11px]">
                        <span
                          className={
                            ev.notify_status === "sent"
                              ? "text-[#22C55E]"
                              : ev.notify_status === "failed"
                              ? "text-[#EF4444]"
                              : "text-[#64748B]"
                          }
                        >
                          {ev.notify_status}
                        </span>
                      </td>
                      <td className="px-4 py-2 font-mono tabular-nums text-[#64748B]">
                        {new Date(ev.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: 阈值规则 */}
      {subTab === "rules" && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={() => setShowRuleForm(!showRuleForm)}
              className="inline-flex items-center gap-1.5 rounded bg-[#38BDF8] px-3 py-1.5 text-xs font-medium text-[#0B0E14] hover:bg-[#7DD3FC]"
            >
              <Plus className="h-3.5 w-3.5" />
              {t("rules.create")}
            </button>
          </div>

          {showRuleForm && (
            <form
              onSubmit={handleCreateRule}
              className="grid grid-cols-1 gap-3 rounded-lg border border-[#232C3D] bg-[#121721] p-4 sm:grid-cols-3"
            >
              <div>
                <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.name")}</label>
                <input
                  required
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 text-xs text-[#E6EDF3]"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.severity")}</label>
                <select
                  value={ruleSeverity}
                  onChange={(e) => setRuleSeverity(e.target.value as "critical" | "warning" | "info")}
                  className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 text-xs text-[#E6EDF3]"
                >
                  <option value="critical">critical</option>
                  <option value="warning">warning</option>
                  <option value="info">info</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.selector")}</label>
                <input
                  value={ruleSelector}
                  onChange={(e) => setRuleSelector(e.target.value)}
                  className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 font-mono text-xs text-[#E6EDF3]"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.metric")}</label>
                <input
                  required
                  value={ruleMetric}
                  onChange={(e) => setRuleMetric(e.target.value)}
                  className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 font-mono text-xs text-[#E6EDF3]"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.operator")}</label>
                  <select
                    value={ruleOp}
                    onChange={(e) =>
                      setRuleOp(e.target.value as ">" | ">=" | "<" | "<=" | "==")
                    }
                    className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#E6EDF3]"
                  >
                    <option value=">">&gt;</option>
                    <option value=">=">&gt;=</option>
                    <option value="<">&lt;</option>
                    <option value="<=">&lt;=</option>
                    <option value="==">==</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.threshold")}</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={ruleThreshold}
                    onChange={(e) => setRuleThreshold(e.target.value)}
                    className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#E6EDF3]"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.forCount")}</label>
                  <input
                    type="number"
                    min={1}
                    value={ruleForCount}
                    onChange={(e) => setRuleForCount(e.target.value)}
                    className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#E6EDF3]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.cooldown")}</label>
                  <input
                    type="number"
                    min={10}
                    value={ruleCooldown}
                    onChange={(e) => setRuleCooldown(e.target.value)}
                    className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#E6EDF3]"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[#8B949E]">
                    {t("rules.groupWindow")}
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={ruleGroupWindow}
                    onChange={(e) => setRuleGroupWindow(e.target.value)}
                    className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#E6EDF3]"
                  />
                </div>
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs text-[#8B949E]">{t("rules.channel")}</label>
                <select
                  value={ruleChannelId}
                  onChange={(e) => setRuleChannelId(e.target.value)}
                  className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 text-xs text-[#E6EDF3]"
                >
                  <option value="">{t("rules.defaultChannel")}</option>
                  {channels.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-end justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowRuleForm(false)}
                  className="rounded border border-[#232C3D] px-3 py-1.5 text-xs text-[#8B949E] hover:text-[#E6EDF3]"
                >
                  {t("rules.cancel")}
                </button>
                <button
                  type="submit"
                  className="rounded bg-[#38BDF8] px-3 py-1.5 text-xs font-medium text-[#0B0E14]"
                >
                  {t("rules.save")}
                </button>
              </div>
            </form>
          )}

          <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
            <table className="w-full text-left text-xs">
              <thead className="bg-[#181F2C] text-[#8B949E]">
                <tr>
                  <th className="px-4 py-2.5 font-medium">{t("rules.name")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.selector")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.metric")}</th>
                  <th className="px-4 py-2.5 font-medium">
                    {t("rules.forCount")} / {t("rules.cooldown")}
                  </th>
                  <th className="px-4 py-2.5 font-medium">{t("rules.enabled")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("alerts.col.actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#232C3D]">
                {rules.map((r) => (
                  <tr key={r.id} className="hover:bg-[#181F2C]">
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-[#E6EDF3]">{r.name}</div>
                      <div className="mt-1">
                        <StatusBadge status={r.severity} />
                      </div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-[#8B949E]">
                      {selectorToText(r.selector) || "*"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[#E6EDF3]">
                      {r.metric_name} {r.operator} {r.threshold}
                    </td>
                    <td className="px-4 py-2.5 font-mono tabular-nums text-[#8B949E]">
                      {r.for_count}x / {r.cooldown_seconds}s
                    </td>
                    <td className="px-4 py-2.5">
                      <button
                        onClick={() => handleToggleRule(r)}
                        className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                          r.is_enabled
                            ? "bg-[#22C55E]/15 text-[#22C55E]"
                            : "bg-[#232C3D] text-[#8B949E]"
                        }`}
                      >
                        {r.is_enabled ? "ON" : "OFF"}
                      </button>
                    </td>
                    <td className="px-4 py-2.5">
                      <button
                        onClick={() => handleDeleteRule(r.id)}
                        className="rounded p-1 text-[#64748B] hover:bg-[#EF4444]/15 hover:text-[#EF4444]"
                        title={t("rules.delete")}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 3: 企业微信渠道 */}
      {subTab === "channels" && (
        <div className="space-y-4">
          <form
            onSubmit={handleCreateChannel}
            className="grid grid-cols-1 gap-3 rounded-lg border border-[#232C3D] bg-[#121721] p-4 sm:grid-cols-3"
          >
            <div>
              <label className="mb-1 block text-xs text-[#8B949E]">{t("channels.name")}</label>
              <input
                required
                placeholder="e.g. SRE On-Call Group"
                value={chName}
                onChange={(e) => setChName(e.target.value)}
                className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 text-xs text-[#E6EDF3]"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-[#8B949E]">{t("channels.webhook")}</label>
              <input
                required
                placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
                value={chWebhook}
                onChange={(e) => setChWebhook(e.target.value)}
                className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 font-mono text-xs text-[#E6EDF3]"
              />
            </div>
            <div className="flex items-end">
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded bg-[#38BDF8] px-3.5 py-1.5 text-xs font-medium text-[#0B0E14] hover:bg-[#7DD3FC]"
              >
                <Plus className="h-3.5 w-3.5" />
                {t("channels.create")}
              </button>
            </div>
          </form>

          <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
            {channels.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-[#8B949E]">
                {t("channels.empty")}
              </div>
            ) : (
              <div className="divide-y divide-[#232C3D]">
                {channels.map((ch) => (
                  <div
                    key={ch.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                  >
                    <div>
                      <div className="font-medium text-[#E6EDF3]">{ch.name}</div>
                      <div className="mt-0.5 font-mono text-[11px] text-[#64748B]">
                        {ch.webhook_preview}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        disabled={testingId === ch.id}
                        onClick={() => handleTestChannel(ch.id)}
                        className="inline-flex items-center gap-1 rounded border border-[#232C3D] bg-[#181F2C] px-2.5 py-1 text-xs text-[#38BDF8] hover:border-[#38BDF8] disabled:opacity-50"
                      >
                        <Send className="h-3 w-3" />
                        {testingId === ch.id ? t("channels.testing") : t("channels.test")}
                      </button>
                      <button
                        onClick={async () => {
                          await api.deleteChannel(ch.id);
                          await loadAll();
                        }}
                        className="rounded p-1 text-[#64748B] hover:bg-[#EF4444]/15 hover:text-[#EF4444]"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
