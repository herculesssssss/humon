import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  Bell,
  ChevronDown,
  ChevronsUpDown,
  Clock,
  Database,
  Globe,
  KeyRound,
  Layers,
  LogOut,
  Menu,
  RefreshCw,
  Search,
  Server,
  Tag,
  Terminal,
  X,
} from "lucide-react";
import {
  api,
  AssetItem,
  DEFAULT_STATUS_THRESHOLDS,
  EnvironmentItem,
  getStoredToken,
  onUnauthorized,
  OverviewResponse,
  setStoredToken,
  StatusThresholds,
  UserInfo,
} from "./api/client";
import { AgentGuideModal } from "./components/AgentGuideModal";
import { AssetDrawer } from "./components/AssetDrawer";
import { ChangePasswordModal } from "./components/ChangePasswordModal";
import { CommandPalette } from "./components/CommandPalette";
import { HumonLogo } from "./components/Logo";
import { Select } from "./components/Select";
import { useI18n } from "./i18n/I18nContext";
import { AlertsPage } from "./pages/AlertsPage";
import { AssetsPage } from "./pages/AssetsPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";

type NavTab = "overview" | "infra" | "db" | "service" | "alerts";

const VALID_TABS: ReadonlySet<string> = new Set(["overview", "infra", "db", "service", "alerts"]);
const VALID_RANGES: ReadonlySet<string> = new Set(["15m", "1h", "6h", "24h", "7d"]);

function readUrlState(): {
  tab: NavTab;
  env: string;
  label: string;
  range: string;
  assetId: number | null;
} {
  const qs = new URLSearchParams(window.location.search);
  const pathTab = window.location.pathname.replace(/^\/+/, "");
  const rawTab = qs.get("tab") || (VALID_TABS.has(pathTab) ? pathTab : "overview");
  const tab = (VALID_TABS.has(rawTab) ? rawTab : "overview") as NavTab;
  const env = qs.get("env") || "all";
  const label = qs.get("label") || "";
  const rawRange = qs.get("range") || "1h";
  const range = VALID_RANGES.has(rawRange) ? rawRange : "1h";
  const rawAsset = qs.get("asset");
  const parsedAsset = rawAsset ? Number(rawAsset) : NaN;
  const assetId = Number.isInteger(parsedAsset) && parsedAsset > 0 ? parsedAsset : null;
  return { tab, env, label, range, assetId };
}

export const App: React.FC = () => {
  const { locale, setLocale, t } = useI18n();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [collectorMode, setCollectorMode] = useState("mock");
  const [statusThresholds, setStatusThresholds] = useState<StatusThresholds>(
    DEFAULT_STATUS_THRESHOLDS
  );

  const initialUrl = readUrlState();
  const [tab, setTab] = useState<NavTab>(initialUrl.tab);
  const [env, setEnv] = useState(initialUrl.env);
  const [labelFilter, setLabelFilter] = useState(initialUrl.label);
  const [timeRange, setTimeRange] = useState(initialUrl.range);
  const [refreshSec, setRefreshSec] = useState<number>(15);

  const [environments, setEnvironments] = useState<EnvironmentItem[]>([]);
  const [labelsMap, setLabelsMap] = useState<Record<string, string[]>>({});
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [assets, setAssets] = useState<AssetItem[]>([]);
  const [activeAlertCount, setActiveAlertCount] = useState(0);
  const [selectedAssetId, setSelectedAssetId] = useState<number | null>(initialUrl.assetId);
  const [refreshing, setRefreshing] = useState(false);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const modeMenuRef = useRef<HTMLDivElement | null>(null);
  const [reloadingCfg, setReloadingCfg] = useState(false);
  const [reloadMsg, setReloadMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [agentGuideOpen, setAgentGuideOpen] = useState(false);
  const [pwdModalOpen, setPwdModalOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const userMenuRef = useRef<HTMLDivElement | null>(null);

  // 将核心筛选与下钻状态同步至 URL Query（默认值省略，保持链接简洁）
  useEffect(() => {
    const qs = new URLSearchParams();
    if (tab !== "overview") qs.set("tab", tab);
    if (env && env !== "all") qs.set("env", env);
    if (labelFilter) qs.set("label", labelFilter);
    if (timeRange !== "1h") qs.set("range", timeRange);
    if (selectedAssetId !== null) qs.set("asset", String(selectedAssetId));

    const search = qs.toString();
    const nextUrl = `${window.location.pathname}${search ? `?${search}` : ""}`;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [tab, env, labelFilter, timeRange, selectedAssetId]);

  useEffect(() => {
    const handlePop = () => {
      const s = readUrlState();
      setTab(s.tab);
      setEnv(s.env);
      setLabelFilter(s.label);
      setTimeRange(s.range);
      setSelectedAssetId(s.assetId);
    };
    window.addEventListener("popstate", handlePop);
    return () => window.removeEventListener("popstate", handlePop);
  }, []);

  // 全局快捷键：⌘K / Ctrl+K 或非输入态下的 `/` 唤起快搜面板
  useEffect(() => {
    if (!user) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((prev) => !prev);
        return;
      }
      if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const tag = (e.target as HTMLElement | null)?.tagName;
        const isEditable =
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          (e.target as HTMLElement | null)?.isContentEditable;
        if (!isEditable) {
          e.preventDefault();
          setCmdOpen(true);
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [user]);

  useEffect(() => {
    onUnauthorized(() => setUser(null));
    api
      .health()
      .then((h) => {
        setCollectorMode(h.collector_mode);
        if (h.status_thresholds) {
          setStatusThresholds(h.status_thresholds);
        }
      })
      .catch(() => {});

    if (!getStoredToken()) {
      setAuthReady(true);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setStoredToken(null))
      .finally(() => setAuthReady(true));
  }, []);

  const refreshData = useCallback(async () => {
    if (!user) return;
    setRefreshing(true);
    try {
      const [envs, lbls, ov, act] = await Promise.all([
        api.environments(),
        api.labels(env),
        api.overview(env, timeRange, labelFilter),
        api.activeAlerts(env),
      ]);
      setEnvironments(envs);
      setLabelsMap(lbls);
      setOverview(ov);
      setActiveAlertCount(act.length);

      if (tab === "infra" || tab === "db" || tab === "service") {
        const list = await api.assets({ env, category: tab, label: labelFilter });
        setAssets(list);
      }
      setLastUpdatedAt(new Date());
      setFetchError(null);
    } catch (err) {
      setFetchError((err as Error).message || t("topbar.fetchError"));
    } finally {
      setRefreshing(false);
    }
  }, [user, env, timeRange, labelFilter, tab, t]);

  useEffect(() => {
    refreshData();
  }, [refreshData]);

  useEffect(() => {
    if (!user || refreshSec <= 0) return;
    const timer = window.setInterval(() => {
      refreshData();
    }, refreshSec * 1000);
    return () => window.clearInterval(timer);
  }, [user, refreshSec, refreshData]);

  useEffect(() => {
    if (!modeMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (modeMenuRef.current && !modeMenuRef.current.contains(e.target as Node)) {
        setModeMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setModeMenuOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [modeMenuOpen]);

  useEffect(() => {
    if (!userMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setUserMenuOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [userMenuOpen]);

  const handleToggleLabel = useCallback((kv: string) => {
    setLabelFilter((prev) => (prev === kv ? "" : kv));
  }, []);

  const handleLogout = () => {
    setStoredToken(null);
    setUser(null);
  };

  const handleReloadConfig = async () => {
    setReloadingCfg(true);
    try {
      const res = await api.reloadConfig();
      if (res.status_thresholds) {
        setStatusThresholds(res.status_thresholds);
      }
      setReloadMsg({
        ok: true,
        text: `${t("topbar.reloadOk")} (${res.stats.assets} assets / ${res.stats.rules} rules)`,
      });
      setModeMenuOpen(false);
      await refreshData();
      window.setTimeout(() => setReloadMsg(null), 3500);
    } catch (err) {
      setReloadMsg({ ok: false, text: (err as Error).message });
      window.setTimeout(() => setReloadMsg(null), 5000);
    } finally {
      setReloadingCfg(false);
    }
  };

  if (!authReady) {
    return <div className="min-h-screen bg-white" />;
  }

  if (!user) {
    return <LoginPage onSuccess={(u) => setUser(u)} />;
  }

  const envOptions = [
    { value: "all", label: t("topbar.env.all") },
    ...environments.map((e) => ({
      value: e.code,
      label: e.name,
      hint: e.code,
    })),
  ];

  const labelOptions = [
    { value: "", label: t("topbar.label.all") },
    ...Object.entries(labelsMap).flatMap(([k, vals]) =>
      vals.map((v) => ({ value: `${k}=${v}`, label: `${k}=${v}` }))
    ),
  ];

  const refreshOptions = [
    { value: "0", label: t("topbar.refresh.off") },
    { value: "15", label: "15s" },
    { value: "30", label: "30s" },
    { value: "60", label: "1m" },
  ];

  const primaryNav: Array<{ key: NavTab; label: string; icon: React.ReactNode }> = [
    { key: "overview", label: t("nav.overview"), icon: <Activity className="h-4 w-4" /> },
  ];

  const assetNav: Array<{ key: NavTab; label: string; icon: React.ReactNode; count?: number }> = [
    {
      key: "infra",
      label: t("nav.infra"),
      icon: <Server className="h-4 w-4" />,
      count: overview?.categories.infra.total,
    },
    {
      key: "db",
      label: t("nav.db"),
      icon: <Database className="h-4 w-4" />,
      count: overview?.categories.db.total,
    },
    {
      key: "service",
      label: t("nav.service"),
      icon: <Globe className="h-4 w-4" />,
      count: overview?.categories.service.total,
    },
  ];

  const alertNav: Array<{ key: NavTab; label: string; icon: React.ReactNode }> = [
    { key: "alerts", label: t("nav.alerts"), icon: <Bell className="h-4 w-4" /> },
  ];

  const renderNavItem = (item: {
    key: NavTab;
    label: string;
    icon: React.ReactNode;
    count?: number;
  }) => {
    const active = tab === item.key;
    return (
      <button
        key={item.key}
        type="button"
        onClick={() => {
          setTab(item.key);
          setMobileNavOpen(false);
        }}
        className={`group relative flex w-full items-center justify-between rounded-[6px] px-3 py-2 text-[14px] transition-colors ${
          active
            ? "border border-[#dfdfdf] bg-white font-medium text-[#111111] shadow-level-1"
            : "border border-transparent text-[#525252] hover:bg-[#efefef]/80 hover:text-[#111111]"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2.5">
          <span className={active ? "text-[#16a34a]" : "text-[#6b7280] group-hover:text-[#111111]"}>
            {item.icon}
          </span>
          <span className="truncate">{item.label}</span>
        </span>
        {item.key === "alerts" && activeAlertCount > 0 ? (
          <span className="rounded-full bg-[#fef2f2] px-2 py-0.5 text-xs font-medium tabular-nums text-[#b91c1c] ring-1 ring-[#fecaca]">
            {activeAlertCount}
          </span>
        ) : item.count !== undefined ? (
          <span className="text-xs font-medium tabular-nums text-[#6b7280]">{item.count}</span>
        ) : null}
      </button>
    );
  };

  const updatedTimeStr = lastUpdatedAt
    ? lastUpdatedAt.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "";

  return (
    <div className="flex h-screen overflow-hidden bg-white text-[#111111]">
      {/* 移动端导航遮罩 */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-30 bg-[#111111]/30 backdrop-blur-[1px] lg:hidden"
          onClick={() => setMobileNavOpen(false)}
        />
      )}

      {/* 左侧导航栏（桌面端常驻，移动端平滑抽屉） */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-60 shrink-0 flex-col border-r border-[#ededed] bg-[#fafafa] transition-transform duration-200 lg:static lg:translate-x-0 ${
          mobileNavOpen ? "translate-x-0 shadow-level-3" : "-translate-x-full"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-[#ededed] px-4">
          <div className="flex items-center gap-2.5">
            <HumonLogo size={26} />
            <span className="text-[16px] font-semibold tracking-[-0.02em] text-[#111111]">
              Humon
            </span>
          </div>
          <div className="flex items-center gap-1">
          <div className="relative" ref={modeMenuRef}>
            <button
              type="button"
              onClick={() => setModeMenuOpen((v) => !v)}
              title={t("topbar.runtimeMode")}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                modeMenuOpen
                  ? "border-[#111111] bg-white text-[#111111]"
                  : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#b5b5b5] hover:text-[#111111]"
              }`}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-[#22c55e]" />
              <span>{collectorMode}</span>
              <ChevronDown className="h-3 w-3 opacity-60" />
            </button>

            {modeMenuOpen && (
              <div className="absolute right-0 top-full z-40 mt-2 w-52 rounded-[10px] border border-[#dfdfdf] bg-white p-3 shadow-level-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[#6b7280]">{t("topbar.runtimeMode")}</span>
                  <span className="font-mono font-medium text-[#111111]">{collectorMode}</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6b7280]">
                  {t("topbar.reloadHint")}
                </p>
                <div className="mt-3 border-t border-[#ededed] pt-2.5">
                  <button
                    type="button"
                    disabled={reloadingCfg}
                    onClick={handleReloadConfig}
                    className="flex w-full items-center justify-center gap-1.5 rounded-[6px] border border-[#dfdfdf] bg-[#fafafa] px-3 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111] hover:bg-white disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${reloadingCfg ? "animate-spin text-[#16a34a]" : ""}`}
                    />
                    <span>{t("topbar.reloadConfig")}</span>
                  </button>
                </div>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label={t("drawer.close")}
            className="rounded-[6px] p-1 text-[#525252] hover:bg-[#efefef] hover:text-[#111111] lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
          </div>
        </div>

        {/* 侧边栏快捷搜索触发器 */}
        <div className="px-3 pt-3">
          <button
            type="button"
            onClick={() => setCmdOpen(true)}
            className="flex h-8 w-full items-center justify-between gap-2 rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-xs text-[#6b7280] transition-colors hover:border-[#c7c7c7] hover:text-[#111111]"
          >
            <span className="flex min-w-0 items-center gap-2 truncate">
              <Search className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{t("topbar.quickSearch")}</span>
            </span>
            <kbd className="shrink-0 rounded border border-[#e5e5e5] bg-[#fafafa] px-1.5 py-0.5 font-mono text-[10px] text-[#525252]">
              ⌘K
            </kbd>
          </button>
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
          <div className="space-y-0.5">{primaryNav.map(renderNavItem)}</div>

          <div className="space-y-1.5">
            <div className="px-3 text-xs font-medium text-[#6b7280]">
              {locale === "zh" ? "监控对象" : "Resources"}
            </div>
            <div className="space-y-0.5">{assetNav.map(renderNavItem)}</div>
          </div>

          <div className="space-y-1.5">
            <div className="px-3 text-xs font-medium text-[#6b7280]">
              {locale === "zh" ? "响应与通知" : "Incident & Rules"}
            </div>
            <div className="space-y-0.5">{alertNav.map(renderNavItem)}</div>
          </div>
        </nav>

        {/* Agent 接入指引入口 */}
        <div className="border-t border-[#ededed] px-3 py-2.5">
          <button
            type="button"
            onClick={() => setAgentGuideOpen(true)}
            className="flex w-full items-center gap-2 rounded-[6px] border border-[#dfdfdf] bg-white px-3 py-1.5 text-xs font-medium text-[#262626] transition-colors hover:border-[#111111] hover:text-[#111111]"
          >
            <Terminal className="h-3.5 w-3.5 text-[#16a34a]" />
            <span>{t("topbar.connectAgent")}</span>
          </button>
        </div>

        <div ref={userMenuRef} className="relative border-t border-[#ededed] p-2">
          <button
            type="button"
            onClick={() => setUserMenuOpen((prev) => !prev)}
            aria-expanded={userMenuOpen}
            className={`flex w-full items-center justify-between gap-2 rounded-[8px] px-2 py-1.5 text-left transition-colors ${
              userMenuOpen ? "bg-[#efefef]" : "hover:bg-[#efefef]"
            }`}
          >
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#111111] text-xs font-semibold text-white">
                {user.username.slice(0, 1).toUpperCase()}
              </div>
              <span className="truncate text-[13px] font-medium text-[#111111]">
                {user.display_name || user.username}
              </span>
            </div>
            <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-[#6b7280]" />
          </button>

          {userMenuOpen && (
            <div className="absolute bottom-full left-2 right-2 z-30 mb-1.5 overflow-hidden rounded-[8px] border border-[#dfdfdf] bg-white p-1 shadow-level-2">
              <button
                type="button"
                onClick={() => {
                  setUserMenuOpen(false);
                  setPwdModalOpen(true);
                }}
                className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-[13px] text-[#262626] transition-colors hover:bg-[#fafafa] hover:text-[#111111]"
              >
                <KeyRound className="h-3.5 w-3.5 text-[#525252]" />
                <span>{t("topbar.changePassword")}</span>
              </button>
              <div className="my-1 border-t border-[#ededed]" />
              <button
                type="button"
                onClick={() => {
                  setUserMenuOpen(false);
                  handleLogout();
                }}
                className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-[13px] text-[#525252] transition-colors hover:bg-[#fef2f2] hover:text-[#b91c1c]"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span>{t("topbar.logout")}</span>
              </button>
            </div>
          )}
        </div>
      </aside>

      {/* 右侧主区域 */}
      <div className="flex min-w-0 flex-1 flex-col bg-white">
        {/* 顶栏 */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-[#ededed] bg-white px-3 sm:gap-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[6px] border border-[#dfdfdf] bg-white text-[#525252] transition-colors hover:border-[#c7c7c7] hover:text-[#111111] lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <Select
              ariaLabel="environment"
              value={env}
              onChange={(val) => {
                setEnv(val);
                setLabelFilter("");
              }}
              options={envOptions}
              prefix={<Layers className="h-3.5 w-3.5" />}
              className="w-32 sm:w-40"
            />

            <Select
              ariaLabel="label-filter"
              value={labelFilter}
              onChange={setLabelFilter}
              options={labelOptions}
              prefix={<Tag className="h-3.5 w-3.5" />}
              className="hidden w-44 md:block"
            />
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {updatedTimeStr && (
              <span
                className="hidden items-center gap-1.5 pr-1 text-xs tabular-nums text-[#6b7280] xl:inline-flex"
                title={`${t("topbar.updatedAt")} ${updatedTimeStr}`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    fetchError ? "bg-[#ef4444]" : "bg-[#22c55e]"
                  }`}
                />
                <span>{updatedTimeStr}</span>
              </span>
            )}

            {/* 时间窗口分段器 */}
            <div className="hidden items-center rounded-[6px] border border-[#e5e5e5] bg-[#fafafa] p-0.5 sm:flex">
              {["15m", "1h", "6h", "24h", "7d"].map((r) => {
                const active = timeRange === r;
                return (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setTimeRange(r)}
                    className={`rounded-[4px] px-2.5 py-1 text-xs font-medium tabular-nums transition-colors ${
                      active
                        ? "bg-white text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                        : "text-[#525252] hover:text-[#111111]"
                    }`}
                  >
                    {r}
                  </button>
                );
              })}
            </div>

            <Select
              ariaLabel="refresh-interval"
              value={String(refreshSec)}
              onChange={(val) => setRefreshSec(Number(val))}
              options={refreshOptions}
              prefix={<Clock className="h-3.5 w-3.5" />}
              align="right"
              className="hidden w-28 sm:block"
            />

            <button
              type="button"
              onClick={refreshData}
              title={t("topbar.refresh.now")}
              className="flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#dfdfdf] bg-white text-[#525252] transition-colors hover:border-[#c7c7c7] hover:text-[#111111]"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshing ? "animate-spin text-[#16a34a]" : ""}`}
              />
            </button>

            <button
              type="button"
              onClick={() => setLocale(locale === "zh" ? "en" : "zh")}
              className="h-8 rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-xs font-medium text-[#525252] transition-colors hover:border-[#c7c7c7] hover:text-[#111111]"
            >
              {locale === "zh" ? "EN" : "中"}
            </button>
          </div>
        </header>

        {/* 主内容区 */}
        <main className="flex-1 overflow-y-auto bg-white">
          <div className="mx-auto max-w-[1400px] px-6 py-6">
            {reloadMsg && (
              <div
                className={`mb-5 flex items-center justify-between gap-3 rounded-[8px] border px-4 py-2.5 text-[13px] ${
                  reloadMsg.ok
                    ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]"
                    : "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
                }`}
              >
                <span>{reloadMsg.text}</span>
                <button
                  type="button"
                  onClick={() => setReloadMsg(null)}
                  className="text-xs opacity-70 hover:opacity-100"
                >
                  ×
                </button>
              </div>
            )}

            {fetchError && (
              <div className="mb-5 flex items-center justify-between gap-3 rounded-[8px] border border-[#fecaca] bg-[#fef2f2] px-4 py-2.5 text-[13px] text-[#b91c1c]">
                <div className="flex items-center gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>
                    {t("topbar.fetchError")} ({fetchError})
                  </span>
                </div>
                <button
                  type="button"
                  onClick={refreshData}
                  className="shrink-0 rounded-[6px] border border-[#fecaca] bg-white px-2.5 py-1 text-xs font-medium text-[#b91c1c] hover:bg-[#fee2e2]"
                >
                  {t("topbar.retry")}
                </button>
              </div>
            )}

            {tab === "overview" && (
              <OverviewPage
                data={overview}
                timeRange={timeRange}
                statusThresholds={statusThresholds}
                activeLabel={labelFilter}
                onToggleLabel={handleToggleLabel}
                onSelectAsset={(id) => setSelectedAssetId(id)}
                onNavigate={(next) => setTab(next)}
              />
            )}
            {(tab === "infra" || tab === "db" || tab === "service") && (
              <AssetsPage
                category={tab}
                assets={assets}
                statusThresholds={statusThresholds}
                activeLabel={labelFilter}
                onToggleLabel={handleToggleLabel}
                onSelectAsset={(id) => setSelectedAssetId(id)}
              />
            )}
            {tab === "alerts" && (
              <AlertsPage
                env={env}
                onRefreshBadge={refreshData}
                onSelectAsset={(id) => setSelectedAssetId(id)}
              />
            )}
          </div>
        </main>
      </div>

      {/* 资产下钻抽屉 */}
      <AssetDrawer
        assetId={selectedAssetId}
        timeRange={timeRange}
        collectorMode={collectorMode}
        statusThresholds={statusThresholds}
        activeLabel={labelFilter}
        onToggleLabel={handleToggleLabel}
        onClose={() => setSelectedAssetId(null)}
        onMutated={refreshData}
      />

      {/* 全局快搜命令面板 (⌘K / /) */}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={(next) => setTab(next)}
        onSelectAsset={(id) => setSelectedAssetId(id)}
        onReloadConfig={handleReloadConfig}
      />

      {/* Agent 接入向导弹窗 */}
      <AgentGuideModal open={agentGuideOpen} onClose={() => setAgentGuideOpen(false)} />
      <ChangePasswordModal
        open={pwdModalOpen}
        onClose={() => setPwdModalOpen(false)}
        onUpdated={(msg) => {
          setReloadMsg({ ok: true, text: msg });
          window.setTimeout(() => setReloadMsg(null), 3500);
        }}
      />
    </div>
  );
};
