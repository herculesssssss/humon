import React, { useState } from "react";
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
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#0B0E14] px-4">
      <div className="w-full max-w-sm rounded-lg border border-[#232C3D] bg-[#121721] p-6">
        <div className="mb-6 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <HumonLogo size={34} />
            <div>
              <h1 className="text-base font-semibold tracking-tight text-[#E6EDF3]">Humon</h1>
              <p className="text-xs text-[#8B949E]">{t("app.subtitle")}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setLocale(locale === "zh" ? "en" : "zh")}
            className="rounded border border-[#232C3D] bg-[#181F2C] px-2 py-1 font-mono text-xs text-[#8B949E] hover:text-[#E6EDF3]"
          >
            {locale === "zh" ? "EN" : "中"}
          </button>
        </div>

        <p className="mb-4 text-xs text-[#8B949E]">{t("login.desc")}</p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#E6EDF3]">
              {t("login.username")}
            </label>
            <input
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-3 py-2 text-sm text-[#E6EDF3] outline-none focus:border-[#38BDF8]"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#E6EDF3]">
              {t("login.password")}
            </label>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded border border-[#232C3D] bg-[#0B0E14] px-3 py-2 text-sm text-[#E6EDF3] outline-none focus:border-[#38BDF8]"
            />
          </div>

          {error && (
            <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#EF4444]">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded bg-[#38BDF8] px-4 py-2 text-sm font-medium text-[#0B0E14] hover:bg-[#7DD3FC] disabled:opacity-60"
          >
            {loading ? t("login.submitting") : t("login.submit")}
          </button>
        </form>
      </div>
    </div>
  );
};
