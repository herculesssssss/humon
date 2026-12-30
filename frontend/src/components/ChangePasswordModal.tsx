import React, { useEffect, useState } from "react";
import { KeyRound, X } from "lucide-react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18nContext";

interface ChangePasswordModalProps {
  open: boolean;
  onClose: () => void;
  onUpdated?: (msg: string) => void;
}

export const ChangePasswordModal: React.FC<ChangePasswordModalProps> = ({
  open,
  onClose,
  onUpdated,
}) => {
  const { t } = useI18n();
  const [currentPwd, setCurrentPwd] = useState("");
  const [newPwd, setNewPwd] = useState("");
  const [confirmPwd, setConfirmPwd] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setCurrentPwd("");
    setNewPwd("");
    setConfirmPwd("");
    setError(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (newPwd.length < 8) {
      setError(t("password.minLen"));
      return;
    }
    if (newPwd !== confirmPwd) {
      setError(t("password.mismatch"));
      return;
    }
    setBusy(true);
    try {
      await api.changePassword(currentPwd, newPwd);
      onUpdated?.(t("password.updated"));
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#111111]/25 px-4 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-sm overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white shadow-level-3">
        <div className="flex items-center justify-between border-b border-[#ededed] px-5 py-4">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-[#16a34a]" />
            <h2 className="text-[15px] font-semibold text-[#111111]">{t("password.title")}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[6px] p-1 text-[#525252] hover:bg-[#fafafa] hover:text-[#111111]"
            aria-label={t("drawer.close")}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          {error && (
            <div className="rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]">
              {error}
            </div>
          )}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#262626]">
              {t("password.current")}
            </label>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={currentPwd}
              onChange={(e) => setCurrentPwd(e.target.value)}
              className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#262626]">
              {t("password.new")}
            </label>
            <input
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={newPwd}
              onChange={(e) => setNewPwd(e.target.value)}
              className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-[#262626]">
              {t("password.confirm")}
            </label>
            <input
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={confirmPwd}
              onChange={(e) => setConfirmPwd(e.target.value)}
              className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
            />
          </div>
          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="h-9 rounded-[6px] border border-[#dfdfdf] bg-white px-3.5 text-[13px] font-medium text-[#111111] hover:border-[#c7c7c7]"
            >
              {t("rules.cancel")}
            </button>
            <button
              type="submit"
              disabled={busy}
              className="h-9 rounded-[6px] bg-[#3ecf8e] px-4 text-[13px] font-medium text-[#111111] transition-colors hover:bg-[#24b47e] disabled:opacity-50"
            >
              {t("password.save")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
