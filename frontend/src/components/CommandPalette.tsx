import React, { useEffect, useMemo, useRef, useState } from "react";
import { Activity, Bell, CornerDownLeft, Database, Globe, RefreshCw, Search, Server, X } from "lucide-react";
import { api, AssetItem } from "../api/client";
import { useI18n } from "../i18n/I18nContext";
import { StatusBadge } from "./StatusBadge";

type NavTab = "overview" | "infra" | "db" | "service" | "alerts";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (tab: NavTab) => void;
  onSelectAsset: (assetId: number) => void;
  onReloadConfig?: () => void;
}

type PaletteEntry =
  | { kind: "page"; id: string; tab: NavTab; label: string; icon: React.ReactNode }
  | { kind: "action"; id: string; label: string; keywords: string; icon: React.ReactNode; run: () => void }
  | { kind: "asset"; id: string; asset: AssetItem };

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  onNavigate,
  onSelectAsset,
  onReloadConfig,
}) => {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const [assets, setAssets] = useState<AssetItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActiveIdx(0);
    setLoading(true);
    api
      .assets({ env: "all" })
      .then((list) => setAssets(list))
      .catch(() => {})
      .finally(() => setLoading(false));
    window.setTimeout(() => inputRef.current?.focus(), 0);
  }, [open]);

  const pageEntries: PaletteEntry[] = useMemo(
    () => [
      { kind: "page", id: "nav-overview", tab: "overview", label: t("nav.overview"), icon: <Activity className="h-4 w-4" /> },
      { kind: "page", id: "nav-infra", tab: "infra", label: t("nav.infra"), icon: <Server className="h-4 w-4" /> },
      { kind: "page", id: "nav-db", tab: "db", label: t("nav.db"), icon: <Database className="h-4 w-4" /> },
      { kind: "page", id: "nav-service", tab: "service", label: t("nav.service"), icon: <Globe className="h-4 w-4" /> },
      { kind: "page", id: "nav-alerts", tab: "alerts", label: t("nav.alerts"), icon: <Bell className="h-4 w-4" /> },
    ],
    [t]
  );

  const actionEntries: PaletteEntry[] = useMemo(
    () =>
      onReloadConfig
        ? [
            {
              kind: "action",
              id: "act-reload-config",
              label: t("topbar.reloadConfig"),
              keywords: "reload config yaml sync 重载 配置 同步",
              icon: <RefreshCw className="h-4 w-4" />,
              run: onReloadConfig,
            },
          ]
        : [],
    [onReloadConfig, t]
  );

  const { matchedPages, matchedActions, matchedAssets, flatEntries } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const pages = q
      ? pageEntries.filter((p) => p.kind === "page" && p.label.toLowerCase().includes(q))
      : pageEntries;

    const actions = q
      ? actionEntries.filter(
          (a) =>
            a.kind === "action" &&
            (a.label.toLowerCase().includes(q) || a.keywords.toLowerCase().includes(q))
        )
      : actionEntries;

    const filteredAssets = assets
      .filter((a) => {
        if (!q) return true;
        const hay = `${a.name} ${a.asset_key} ${a.target} ${a.env} ${a.category} ${Object.entries(
          a.labels
        )
          .map(([k, v]) => `${k}=${v}`)
          .join(" ")}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 12)
      .map<PaletteEntry>((asset) => ({ kind: "asset", id: `asset-${asset.id}`, asset }));

    return {
      matchedPages: pages,
      matchedActions: actions,
      matchedAssets: filteredAssets,
      flatEntries: [...pages, ...actions, ...filteredAssets],
    };
  }, [query, pageEntries, actionEntries, assets]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  const executeEntry = (entry: PaletteEntry | undefined) => {
    if (!entry) return;
    if (entry.kind === "page") {
      onNavigate(entry.tab);
    } else if (entry.kind === "action") {
      entry.run();
    } else {
      onSelectAsset(entry.asset.id);
    }
    onClose();
  };

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIdx((i) => (flatEntries.length === 0 ? 0 : (i + 1) % flatEntries.length));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIdx((i) =>
          flatEntries.length === 0 ? 0 : (i - 1 + flatEntries.length) % flatEntries.length
        );
      } else if (e.key === "Enter") {
        e.preventDefault();
        executeEntry(flatEntries[activeIdx]);
      }
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, flatEntries, activeIdx]);

  if (!open) return null;

  const categoryIcon = (cat: AssetItem["category"]) => {
    if (cat === "infra") return <Server className="h-3.5 w-3.5 text-[#525252]" />;
    if (cat === "db") return <Database className="h-3.5 w-3.5 text-[#525252]" />;
    return <Globe className="h-3.5 w-3.5 text-[#525252]" />;
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-[#111111]/25 px-4 pt-[12vh] backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-xl overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white shadow-level-3">
        {/* 搜索输入栏 */}
        <div className="flex items-center gap-3 border-b border-[#ededed] px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-[#6b7280]" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("cmd.placeholder")}
            className="flex-1 bg-transparent text-sm text-[#111111] placeholder-[#8c8c8c] focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            className="rounded-[6px] p-1 text-[#6b7280] hover:bg-[#fafafa] hover:text-[#111111]"
            aria-label={t("cmd.hint.close")}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 结果列表 */}
        <div className="max-h-[380px] overflow-y-auto p-2">
          {flatEntries.length === 0 ? (
            <div className="py-10 text-center text-[13px] text-[#6b7280]">
              {loading ? t("drawer.loading") : t("cmd.empty")}
            </div>
          ) : (
            <div className="space-y-2">
              {matchedPages.length > 0 && (
                <div>
                  <div className="px-2.5 py-1 text-[11px] font-medium text-[#6b7280]">
                    {t("cmd.section.pages")}
                  </div>
                  {matchedPages.map((entry, idx) => {
                    if (entry.kind !== "page") return null;
                    const active = idx === activeIdx;
                    return (
                      <button
                        key={entry.id}
                        type="button"
                        onMouseEnter={() => setActiveIdx(idx)}
                        onClick={() => executeEntry(entry)}
                        className={`flex w-full items-center justify-between rounded-[6px] px-2.5 py-2 text-left text-[13px] transition-colors ${
                          active ? "bg-[#f5f5f5] font-medium text-[#111111]" : "text-[#262626]"
                        }`}
                      >
                        <span className="flex items-center gap-2.5">
                          <span className={active ? "text-[#16a34a]" : "text-[#6b7280]"}>
                            {entry.icon}
                          </span>
                          <span>{entry.label}</span>
                        </span>
                        {active && <CornerDownLeft className="h-3.5 w-3.5 text-[#6b7280]" />}
                      </button>
                    );
                  })}
                </div>
              )}

              {matchedActions.length > 0 && (
                <div>
                  <div className="px-2.5 py-1 text-[11px] font-medium text-[#6b7280]">
                    {t("cmd.section.actions")}
                  </div>
                  {matchedActions.map((entry, localIdx) => {
                    if (entry.kind !== "action") return null;
                    const globalIdx = matchedPages.length + localIdx;
                    const active = globalIdx === activeIdx;
                    return (
                      <button
                        key={entry.id}
                        type="button"
                        onMouseEnter={() => setActiveIdx(globalIdx)}
                        onClick={() => executeEntry(entry)}
                        className={`flex w-full items-center justify-between rounded-[6px] px-2.5 py-2 text-left text-[13px] transition-colors ${
                          active ? "bg-[#f5f5f5] font-medium text-[#111111]" : "text-[#262626]"
                        }`}
                      >
                        <span className="flex items-center gap-2.5">
                          <span className={active ? "text-[#16a34a]" : "text-[#6b7280]"}>
                            {entry.icon}
                          </span>
                          <span>{entry.label}</span>
                        </span>
                        {active && <CornerDownLeft className="h-3.5 w-3.5 text-[#6b7280]" />}
                      </button>
                    );
                  })}
                </div>
              )}

              {matchedAssets.length > 0 && (
                <div>
                  <div className="px-2.5 py-1 text-[11px] font-medium text-[#6b7280]">
                    {t("cmd.section.assets")}
                  </div>
                  {matchedAssets.map((entry, localIdx) => {
                    if (entry.kind !== "asset") return null;
                    const globalIdx = matchedPages.length + matchedActions.length + localIdx;
                    const active = globalIdx === activeIdx;
                    const { asset } = entry;
                    return (
                      <button
                        key={entry.id}
                        type="button"
                        onMouseEnter={() => setActiveIdx(globalIdx)}
                        onClick={() => executeEntry(entry)}
                        className={`flex w-full items-center justify-between gap-3 rounded-[6px] px-2.5 py-2 text-left transition-colors ${
                          active ? "bg-[#f5f5f5]" : ""
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2.5">
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[6px] border border-[#ededed] bg-white">
                            {categoryIcon(asset.category)}
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="truncate text-[13px] font-medium text-[#111111]">
                                {asset.name}
                              </span>
                              <span className="text-xs text-[#6b7280]">{asset.env}</span>
                            </div>
                            <div className="truncate text-xs tabular-nums text-[#6b7280]">
                              {asset.target}
                            </div>
                          </div>
                        </div>
                        <StatusBadge status={asset.status} />
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>

        {/* 底部键盘快捷键提示 */}
        <div className="flex items-center justify-between border-t border-[#ededed] bg-[#fafafa] px-4 py-2 text-[11px] text-[#6b7280]">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded border border-[#dfdfdf] bg-white px-1.5 py-0.5 font-mono text-[10px] text-[#262626]">
                ↑↓
              </kbd>
              {t("cmd.hint.navigate")}
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="rounded border border-[#dfdfdf] bg-white px-1.5 py-0.5 font-mono text-[10px] text-[#262626]">
                ↵
              </kbd>
              {t("cmd.hint.open")}
            </span>
          </div>
          <span className="inline-flex items-center gap-1">
            <kbd className="rounded border border-[#dfdfdf] bg-white px-1.5 py-0.5 font-mono text-[10px] text-[#262626]">
              ESC
            </kbd>
            {t("cmd.hint.close")}
          </span>
        </div>
      </div>
    </div>
  );
};
