import React, { useState } from "react";
import { ArrowRight } from "lucide-react";
import { api, setStoredToken, UserInfo } from "../api/client";
import { HumonLogo } from "../components/Logo";
import { useI18n } from "../i18n/I18nContext";

interface LoginPageProps {
  onSuccess: (user: UserInfo) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onSuccess }) => {
  const { locale, setLocale, t } = useI18n();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await api.login(username.trim(), password);
      setStoredToken(res.access_token);
      onSuccess(res.user);
    } catch {
      setError(t("login.error"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="grid min-h-screen grid-cols-1 bg-white lg:grid-cols-12">
      {/* 左侧登录表单区 */}
      <div className="flex flex-col justify-between px-6 py-6 sm:px-12 lg:col-span-5 lg:border-r lg:border-[#ededed]">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <HumonLogo size={28} />
            <span className="text-[16px] font-semibold tracking-[-0.02em] text-[#111111]">
              Humon
            </span>
          </div>
          <button
            type="button"
            onClick={() => setLocale(locale === "zh" ? "en" : "zh")}
            className="h-8 rounded-[6px] border border-[#dfdfdf] bg-white px-2.5 text-xs font-medium text-[#525252] transition-colors hover:border-[#c7c7c7] hover:text-[#111111]"
          >
            {locale === "zh" ? "EN" : "中文"}
          </button>
        </div>

        <div className="mx-auto my-auto w-full max-w-[360px] py-12">
          <h1 className="text-[28px] font-semibold leading-[1.2] tracking-[-0.025em] text-[#111111]">
            {t("login.title")}
          </h1>
          <p className="mt-2 text-sm text-[#525252]">{t("login.desc")}</p>

          <form onSubmit={handleSubmit} className="mt-8 space-y-4">
            <div>
              <label
                htmlFor="humon-username"
                className="mb-1.5 block text-[13px] font-medium text-[#262626]"
              >
                {t("login.username")}
              </label>
              <input
                id="humon-username"
                type="text"
                required
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="h-10 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-sm text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="humon-password"
                className="mb-1.5 block text-[13px] font-medium text-[#262626]"
              >
                {t("login.password")}
              </label>
              <input
                id="humon-password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="h-10 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-sm text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
              />
            </div>

            {error && (
              <div className="rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[13px] text-[#b91c1c]">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-[6px] bg-[#3ecf8e] px-4 text-sm font-medium text-[#111111] transition-colors hover:bg-[#24b47e] disabled:cursor-not-allowed disabled:opacity-60"
            >
              <span>{loading ? t("login.submitting") : t("login.submit")}</span>
              {!loading && <ArrowRight className="h-4 w-4" />}
            </button>
          </form>
        </div>

        <div className="flex items-center justify-between text-xs text-[#6b7280]">
          <span>{t("app.subtitle")}</span>
          <span className="tabular-nums">v0.1.0</span>
        </div>
      </div>

      {/* 右侧产品实况与开发者终端预览区 */}
      <div className="hidden flex-col justify-center bg-[#fafafa] px-12 py-12 lg:col-span-7 lg:flex">
        <div className="mx-auto w-full max-w-[540px] space-y-5">
          <div className="space-y-2">
            <h2 className="text-[28px] font-semibold leading-[1.25] tracking-[-0.025em] text-[#111111]">
              {locale === "zh"
                ? "面向基础设施与服务的轻量观测台"
                : "Quietly precise observability for your fleet"}
            </h2>
            <p className="text-[14px] leading-relaxed text-[#525252]">
              {locale === "zh"
                ? "单二进制 Go Agent 零依赖上报，标签选择器规则引擎防抖合并，异常与恢复自动推送至团队群。"
                : "Zero-dependency Go agent ingestion, label-selector alert rules with grouping and cooldown, and instant team notifications."}
            </p>
          </div>

          <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-[#1c1c1c] text-white shadow-level-2">
            <div className="flex items-center justify-between border-b border-[#2e2e2e] px-4 py-2.5">
              <div className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-[#3a3a3a]" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#3a3a3a]" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#3a3a3a]" />
              </div>
              <span className="font-mono text-xs text-[#b2b2b2]">humon-agent · push</span>
            </div>
            <div className="space-y-2 p-4 font-mono text-[13px] leading-relaxed">
              <div className="text-[#b2b2b2]">
                <span className="text-[#3ecf8e]">$</span> ./humon-agent --server
                http://10.0.0.10:8000 --env prod --labels role=api,zone=az-a
              </div>
              <div className="pt-1 text-[#e5e5e5]">
                <span className="text-[#3ecf8e]">[ok]</span> registered asset{" "}
                <span className="text-white">prod-api-01</span> (10.0.2.14)
              </div>
              <div className="text-[#e5e5e5]">
                <span className="text-[#3ecf8e]">[ok]</span> push /api/ingest{" "}
                <span className="text-[#b2b2b2]">cpu=28.4% mem=61.2% disk=44.0% load=1.12</span>
              </div>
              <div className="text-[#e5e5e5]">
                <span className="text-[#3ecf8e]">[ok]</span> alert-engine evaluated 4 rules ·{" "}
                <span className="text-[#3ecf8e]">0 firing</span>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-3 divide-x divide-[#ededed] overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white shadow-level-1">
            <div className="px-4 py-3.5">
              <div className="text-xs text-[#6b7280]">
                {locale === "zh" ? "采集模式" : "Ingestion"}
              </div>
              <div className="mt-1 text-sm font-semibold text-[#111111]">Push + Pull</div>
            </div>
            <div className="px-4 py-3.5">
              <div className="text-xs text-[#6b7280]">
                {locale === "zh" ? "存储引擎" : "Storage"}
              </div>
              <div className="mt-1 text-sm font-semibold text-[#111111]">SQLite WAL</div>
            </div>
            <div className="px-4 py-3.5">
              <div className="text-xs text-[#6b7280]">
                {locale === "zh" ? "告警防抖" : "Alerting"}
              </div>
              <div className="mt-1 flex items-center gap-1.5 text-sm font-semibold text-[#111111]">
                <span className="h-2 w-2 rounded-full bg-[#22c55e]" />
                <span>Grouped</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
