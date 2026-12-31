import React, { useEffect, useState } from "react";
import { Check, Copy, Terminal, X } from "lucide-react";
import { useI18n } from "../i18n/I18nContext";

interface AgentGuideModalProps {
  open: boolean;
  onClose: () => void;
}

export const AgentGuideModal: React.FC<AgentGuideModalProps> = ({ open, onClose }) => {
  const { t } = useI18n();
  const defaultOrigin =
    typeof window !== "undefined" ? window.location.origin : "http://10.0.0.10:8000";
  const [serverUrl, setServerUrl] = useState(defaultOrigin);
  const [envCode, setEnvCode] = useState("prod");
  const [labelsText, setLabelsText] = useState("role=api,zone=az-a");
  const [watchServicesText, setWatchServicesText] = useState("");
  const [watchProcsText, setWatchProcsText] = useState("");
  const [logSourcesText, setLogSourcesText] = useState("");
  const [logMinLevel, setLogMinLevel] = useState<"DEBUG" | "WARN" | "ERROR">("DEBUG");
  const [runMode, setRunMode] = useState<"systemd" | "foreground">("systemd");
  const [copiedBlock, setCopiedBlock] = useState<"build" | "run" | "yaml" | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const buildCmd = `cd agent && make build-linux-amd64
# output: agent/bin/humon-agent-linux-amd64`;

  const envLines = [
    `HUMON_SERVER=${serverUrl.trim() || defaultOrigin}`,
    `HUMON_TOKEN=<YOUR_AGENT_TOKEN>`,
    `HUMON_ENV=${envCode.trim() || "prod"}`,
    labelsText.trim() ? `HUMON_LABELS=${labelsText.trim()}` : null,
    watchServicesText.trim() ? `HUMON_WATCH_SERVICES=${watchServicesText.trim()}` : null,
    watchProcsText.trim() ? `HUMON_WATCH_PROCS=${watchProcsText.trim()}` : null,
    logSourcesText.trim() ? `HUMON_LOG_SOURCES=${logSourcesText.trim()}` : null,
    (logSourcesText.trim() || watchServicesText.includes(":/")) && logMinLevel !== "DEBUG"
      ? `HUMON_LOG_MIN_LEVEL=${logMinLevel}`
      : null,
    (logSourcesText.trim() || watchServicesText.includes(":/")) && runMode === "systemd"
      ? `HUMON_STATE_FILE=/var/lib/humon-agent/offsets.json`
      : null,
  ].filter(Boolean) as string[];

  const servicesYamlSample = `services:
  - name: arrangework
    port: 9087
    match: /data/ecp3-dev/arrangework
    log: /data/ecp3-dev/arrangework/logs/app.log
  - name: wy-charge
    port: 8092
    match: /data/ecp3-dev/wy-charge`;

  const foregroundCmd = [...envLines.map((l) => `${l} \\`), `./humon-agent-linux-amd64`].join("\n");

  const systemdCmd = `sudo install -m 0755 ./humon-agent-linux-amd64 /usr/local/bin/humon-agent
sudo tee /etc/humon-agent.env >/dev/null <<'EOF'
${envLines.join("\n")}
EOF
sudo chmod 600 /etc/humon-agent.env

sudo tee /etc/systemd/system/humon-agent.service >/dev/null <<'EOF'
[Unit]
Description=Humon Lightweight Monitoring Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/humon-agent.env
ExecStart=/usr/local/bin/humon-agent
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload && sudo systemctl enable --now humon-agent`;

  const runCmd = runMode === "systemd" ? systemdCmd : foregroundCmd;

  const handleCopy = async (kind: "build" | "run" | "yaml", text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedBlock(kind);
      window.setTimeout(() => setCopiedBlock((cur) => (cur === kind ? null : cur)), 1800);
    } catch {
      // ignore clipboard errors in restricted contexts
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#111111]/25 px-4 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white shadow-level-3">
        <div className="flex shrink-0 items-center justify-between border-b border-[#ededed] px-6 py-4">
          <div className="flex items-center gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-[6px] bg-[#171717] text-[#3ecf8e]">
              <Terminal className="h-4 w-4" />
            </span>
            <h2 className="text-[16px] font-semibold text-[#111111]">{t("agentGuide.title")}</h2>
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

        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          <p className="text-[13px] text-[#525252]">{t("agentGuide.desc")}</p>

          {/* 参数定制栏 */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                {t("agentGuide.server")}
              </label>
              <input
                value={serverUrl}
                onChange={(e) => setServerUrl(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                {t("agentGuide.env")}
              </label>
              <input
                value={envCode}
                onChange={(e) => setEnvCode(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                {t("agentGuide.labels")}
              </label>
              <input
                value={labelsText}
                onChange={(e) => setLabelsText(e.target.value)}
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] focus:border-[#111111] focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                {t("agentGuide.watchServices")}
              </label>
              <input
                value={watchServicesText}
                onChange={(e) => setWatchServicesText(e.target.value)}
                placeholder="arrangework:9087,wy-charge:8092:/data/ecp3-dev/wy-charge/logs/app.log"
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-[#262626]">
                {t("agentGuide.watchProcs")}
              </label>
              <input
                value={watchProcsText}
                onChange={(e) => setWatchProcsText(e.target.value)}
                placeholder="nginx,wy-charge=/data/ecp3-dev/wy-charge"
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <label className="block text-xs font-medium text-[#262626]">
                  {t("agentGuide.logSources")}
                </label>
                {logSourcesText.trim() && (
                  <select
                    value={logMinLevel}
                    onChange={(e) =>
                      setLogMinLevel(e.target.value as "DEBUG" | "WARN" | "ERROR")
                    }
                    className="rounded-[4px] border border-[#dfdfdf] bg-[#fafafa] px-1.5 py-0.5 text-[11px] text-[#262626] focus:border-[#111111] focus:outline-none"
                    aria-label="Minimum log level"
                  >
                    <option value="DEBUG">ALL</option>
                    <option value="WARN">WARN+</option>
                    <option value="ERROR">ERROR</option>
                  </select>
                )}
              </div>
              <input
                value={logSourcesText}
                onChange={(e) => setLogSourcesText(e.target.value)}
                placeholder="order-service=/data/logs/order-service/app.log"
                className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white px-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] focus:border-[#111111] focus:outline-none"
              />
            </div>
          </div>

          {/* Step 1: Build */}
          <div className="space-y-2">
            <div className="text-xs font-medium text-[#262626]">{t("agentGuide.step1")}</div>
            <div className="overflow-hidden rounded-[8px] border border-[#dfdfdf] bg-[#1c1c1c] text-white">
              <div className="flex items-center justify-between border-b border-[#2e2e2e] px-3.5 py-2 text-xs text-[#b2b2b2]">
                <span className="font-mono">shell</span>
                <button
                  type="button"
                  onClick={() => handleCopy("build", buildCmd)}
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#3a3a3a] bg-[#262626] px-2 py-0.5 text-[11px] text-white hover:border-[#737373]"
                >
                  {copiedBlock === "build" ? (
                    <>
                      <Check className="h-3 w-3 text-[#3ecf8e]" />
                      {t("agentGuide.copied")}
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      {t("agentGuide.copy")}
                    </>
                  )}
                </button>
              </div>
              <pre className="whitespace-pre-wrap break-words overflow-x-hidden p-3.5 font-mono text-xs leading-relaxed text-[#e5e5e5] [overflow-wrap:anywhere]">
                {buildCmd}
              </pre>
            </div>
          </div>

          {/* Step 2: Run */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-medium text-[#262626]">
                {runMode === "systemd" ? t("agentGuide.step2Systemd") : t("agentGuide.step2")}
              </div>
              <div className="flex items-center rounded-[6px] border border-[#e5e5e5] bg-[#fafafa] p-0.5 text-[11px]">
                {(["systemd", "foreground"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setRunMode(m)}
                    className={`rounded-[4px] px-2 py-0.5 transition-colors ${
                      runMode === m
                        ? "bg-white font-medium text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                        : "text-[#525252] hover:text-[#111111]"
                    }`}
                  >
                    {t(`agentGuide.mode.${m}`)}
                  </button>
                ))}
              </div>
            </div>
            <div className="overflow-hidden rounded-[8px] border border-[#dfdfdf] bg-[#1c1c1c] text-white">
              <div className="flex items-center justify-between border-b border-[#2e2e2e] px-3.5 py-2 text-xs text-[#b2b2b2]">
                <span className="font-mono">bash</span>
                <button
                  type="button"
                  onClick={() => handleCopy("run", runCmd)}
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#3a3a3a] bg-[#262626] px-2 py-0.5 text-[11px] text-white hover:border-[#737373]"
                >
                  {copiedBlock === "run" ? (
                    <>
                      <Check className="h-3 w-3 text-[#3ecf8e]" />
                      {t("agentGuide.copied")}
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      {t("agentGuide.copy")}
                    </>
                  )}
                </button>
              </div>
              <pre className="max-h-56 whitespace-pre-wrap break-words overflow-x-hidden overflow-y-auto p-3.5 font-mono text-xs leading-relaxed text-[#e5e5e5] [overflow-wrap:anywhere]">
                {runCmd}
              </pre>
            </div>
            <p className="text-xs text-[#6b7280]">{t("agentGuide.tokenHint")}</p>
          </div>

          <details className="rounded-[8px] border border-[#ededed] bg-[#fafafa] px-3.5 py-2.5 text-xs text-[#525252]">
            <summary className="cursor-pointer select-none font-medium text-[#262626]">
              {t("agentGuide.servicesYaml")}
            </summary>
            <div className="mt-2.5 overflow-hidden rounded-[6px] border border-[#dfdfdf] bg-[#1c1c1c] text-white">
              <div className="flex items-center justify-between border-b border-[#2e2e2e] px-3 py-1.5 text-[11px] text-[#b2b2b2]">
                <span className="font-mono">HUMON_SERVICES_FILE=/etc/humon-agent/services.yaml</span>
                <button
                  type="button"
                  onClick={() => handleCopy("yaml", servicesYamlSample)}
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#3a3a3a] bg-[#262626] px-2 py-0.5 text-[11px] text-white hover:border-[#737373]"
                >
                  {copiedBlock === "yaml" ? (
                    <>
                      <Check className="h-3 w-3 text-[#3ecf8e]" />
                      {t("agentGuide.copied")}
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      {t("agentGuide.copy")}
                    </>
                  )}
                </button>
              </div>
              <pre className="whitespace-pre-wrap break-words overflow-x-hidden p-3 font-mono text-xs leading-relaxed text-[#e5e5e5] [overflow-wrap:anywhere]">
                {servicesYamlSample}
              </pre>
            </div>
          </details>
        </div>
      </div>
    </div>
  );
};
