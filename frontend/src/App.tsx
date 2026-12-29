import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Database,
  Globe,
  LogOut,
  RefreshCw,
  Server,
} from "lucide-react";
import {
  api,
  AssetItem,
  EnvironmentItem,
  getStoredToken,
  onUnauthorized,
  OverviewResponse,
  setStoredToken,
  UserInfo,
} from "./api/client";
import { AssetDrawer } from "./components/AssetDrawer";
import { HumonLogo } from "./components/Logo";
import { useI18n } from "./i18n/I18nContext";
import { AlertsPage } from "./pages/AlertsPage";
import { AssetsPage } from "./pages/AssetsPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";

type NavTab = "overview" | "infra" | "db" | "service" | "alerts";

export const App: React.FC = () => {
  const { locale, setLocale, t } = useI18n();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [collectorMode, setCollectorMode] = useState("mock");

  const [tab, setTab] = useState<NavTab>("overview");
  const [env, setEnv] = useState("all");
  const [labelFilter, setLabelFilter] = useState("");
  const [timeRange, setTimeRange] = useState("1h");
  const [refreshSec, setRefreshSec] = useState<number>(15);

  const [environments, setEnvironments] = useState<EnvironmentItem[]>([]);
  const [labelsMap, setLabelsMap] = useState<Record<string, string[]>>({});
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [assets, setAssets] = useState<AssetItem[]>([]);
  const [activeAlertCount, setActiveAlertCount] = useState(0);
  const [selectedAssetId, setSelectedAssetId] = useState<number | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    onUnauthorized(() => setUser(null));
    api
      .health()
      .then((h) => setCollectorMode(h.collector_mode))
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
    } finally {
      setRefreshing(false);
    }
  }, [user, env, timeRange, labelFilter, tab]);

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

  const handleLogout = () => {
    setStoredToken(null);
    setUser(null);
  };

  if (!authReady) {
    return <div className="min-h-screen bg-[#0B0E14]" />;
  }

  if (!user) {
    return <LoginPage onSuccess={(u) => setUser(u)} />;
  }

  const labelOptions: string[] = [];
  Object.entries(labelsMap).forEach(([k, vals]) => {
    vals.forEach((v) => labelOptions.push(`${k}=${v}`));
  });

  const navItems: Array<{ key: NavTab; label: string; icon: React.ReactNode }> = [
    { key: "overview", label: t("nav.overview"), icon: <Activity className="h-4 w-4" /> },
    { key: "infra", label: t("nav.infra"), icon: <Server className="h-4 w-4" /> },
    { key: "db", label: t("nav.db"), icon: <Database className="h-4 w-4" /> },
    { key: "service", label: t("nav.service"), icon: <Globe className="h-4 w-4" /> },
    { key: "alerts", label: t("nav.alerts"), icon: <Bell className="h-4 w-4" /> },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-[#0B0E14] text-[#E6EDF3]">
      {/* 左侧固定导航 */}
      <aside className="flex w-56 shrink-0 flex-col border-r border-[#232C3D] bg-[#121721]">
        <div className="flex h-14 items-center gap-2.5 border-b border-[#232C3D] px-4">
          <HumonLogo size={28} />
          <div>
            <div className="text-sm font-semibold tracking-tight text-[#E6EDF3]">Humon</div>
            <div className="font-mono text-[10px] text-[#64748B]">{collectorMode}</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-2.5">
          {navItems.map((item) => {
            const active = tab === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setTab(item.key)}
                className={`flex w-full items-center justify-between rounded px-3 py-2 text-xs font-medium transition-colors ${
                  active
                    ? "bg-[#181F2C] text-[#38BDF8] ring-1 ring-[#38BDF8]/30"
                    : "text-[#8B949E] hover:bg-[#181F2C]/60 hover:text-[#E6EDF3]"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  {item.icon}
                  {item.label}
                </span>
                {item.key === "alerts" && activeAlertCount > 0 && (
                  <span className="rounded bg-[#EF4444]/20 px-1.5 py-0.5 font-mono text-[10px] text-[#EF4444]">
                    {activeAlertCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="flex items-center justify-between border-t border-[#232C3D] px-4 py-3 text-xs text-[#8B949E]">
          <span className="truncate font-mono">{user.username}</span>
          <button
            onClick={handleLogout}
            title={t("topbar.logout")}
            className="rounded p-1 hover:bg-[#181F2C] hover:text-[#E6EDF3]"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </aside>

      {/* 右侧主区域 */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* 全局顶栏 */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[#232C3D] bg-[#121721] px-5">
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label="environment"
              value={env}
              onChange={(e) => {
                setEnv(e.target.value);
                setLabelFilter("");
              }}
              className="rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 text-xs text-[#E6EDF3] outline-none focus:border-[#38BDF8]"
            >
              <option value="all">{t("topbar.env.all")}</option>
              {environments.map((e) => (
                <option key={e.code} value={e.code}>
                  {e.name} ({e.code})
                </option>
              ))}
            </select>

            <select
              aria-label="label-filter"
              value={labelFilter}
              onChange={(e) => setLabelFilter(e.target.value)}
              className="rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 font-mono text-xs text-[#E6EDF3] outline-none focus:border-[#38BDF8]"
            >
              <option value="">{t("topbar.label.all")}</option>
              {labelOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2">
            {/* 时间窗口 */}
            <div className="hidden items-center rounded border border-[#232C3D] bg-[#0B0E14] p-0.5 sm:flex">
              {["15m", "1h", "6h", "24h", "7d"].map((r) => (
                <button
                  key={r}
                  onClick={() => setTimeRange(r)}
                  className={`rounded px-2 py-1 font-mono text-[11px] ${
                    timeRange === r
                      ? "bg-[#181F2C] text-[#38BDF8]"
                      : "text-[#8B949E] hover:text-[#E6EDF3]"
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>

            {/* 自动刷新 */}
            <select
              aria-label="refresh-interval"
              value={refreshSec}
              onChange={(e) => setRefreshSec(Number(e.target.value))}
              className="rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-1.5 font-mono text-xs text-[#8B949E] outline-none focus:border-[#38BDF8]"
            >
              <option value={0}>{t("topbar.refresh.off")}</option>
              <option value={15}>15s</option>
              <option value={30}>30s</option>
              <option value={60}>1m</option>
            </select>

            <button
              onClick={refreshData}
              title={t("topbar.refresh.now")}
              className="rounded border border-[#232C3D] bg-[#0B0E14] p-1.5 text-[#8B949E] hover:border-[#38BDF8] hover:text-[#E6EDF3]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin text-[#38BDF8]" : ""}`} />
            </button>

            <button
              onClick={() => setLocale(locale === "zh" ? "en" : "zh")}
              className="rounded border border-[#232C3D] bg-[#0B0E14] px-2.5 py-1.5 font-mono text-xs text-[#8B949E] hover:border-[#38BDF8] hover:text-[#E6EDF3]"
            >
              {locale === "zh" ? "EN" : "中"}
            </button>
          </div>
        </header>

        {/* 主内容区 */}
        <main className="flex-1 overflow-y-auto p-5">
          {tab === "overview" && (
            <OverviewPage
              data={overview}
              onSelectAsset={(id) => setSelectedAssetId(id)}
              onNavigate={(next) => setTab(next)}
            />
          )}
          {(tab === "infra" || tab === "db" || tab === "service") && (
            <AssetsPage
              category={tab}
              assets={assets}
              onSelectAsset={(id) => setSelectedAssetId(id)}
            />
          )}
          {tab === "alerts" && <AlertsPage env={env} onRefreshBadge={refreshData} />}
        </main>
      </div>

      {/* 下钻抽屉 */}
      <AssetDrawer
        assetId={selectedAssetId}
        timeRange={timeRange}
        collectorMode={collectorMode}
        onClose={() => setSelectedAssetId(null)}
        onMutated={refreshData}
      />
    </div>
  );
};
