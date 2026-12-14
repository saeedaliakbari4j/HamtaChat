import React, { useEffect, useState } from "react";
import {
  Activity,
  Bot,
  Coins,
  Download,
  HardDrive,
  RotateCcw,
  Save,
  Server,
  Shield,
  Sliders,
  Upload,
  Users,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang, TRANSLATIONS, formatLocalDate } from "../lib/i18n";

export const AdminPanel: React.FC<{ lang: Lang }> = ({ lang }) => {
  const t = TRANSLATIONS[lang];
  const [tab, setTab] = useState<"status" | "llm" | "providers" | "users" | "copilot" | "logs">("status");
  const [liveStatus, setLiveStatus] = useState<any>(null);
  const [analytics, setAnalytics] = useState<any>(null);
  const [llmCfg, setLlmCfg] = useState<any>({});
  const [versions, setVersions] = useState<any[]>([]);
  const [presets, setPresets] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [roles, setRoles] = useState<any[]>([]);
  const [sysSettings, setSysSettings] = useState<any>({});
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [msg, setMsg] = useState("");

  // Copilot state
  const [copilotText, setCopilotText] = useState("");
  const [proposal, setProposal] = useState<any>(null);

  // New provider form
  const [pName, setPName] = useState("");
  const [pType, setPType] = useState<"ollama" | "vllm" | "mock">("ollama");
  const [pUrl, setPUrl] = useState("http://localhost:11434");
  const [pModel, setPModel] = useState("qwen2.5:7b");

  // Grant credit form
  const [grantUserId, setGrantUserId] = useState<number>(0);
  const [grantDelta, setGrantDelta] = useState<number>(25);

  const loadAll = async () => {
    try {
      const [st, an, llm, prs, provs, usrs, rls, sys, logs] = await Promise.all([
        apiFetch("/api/admin/live-status"),
        apiFetch("/api/admin/analytics"),
        apiFetch("/api/admin/llm-settings"),
        apiFetch("/api/admin/presets"),
        apiFetch("/api/admin/providers"),
        apiFetch("/api/admin/users"),
        apiFetch("/api/admin/roles"),
        apiFetch("/api/admin/system-settings"),
        apiFetch("/api/admin/audit-logs?limit=40"),
      ]);
      setLiveStatus(st);
      setAnalytics(an);
      setLlmCfg(llm.config || {});
      setVersions(llm.versions || []);
      setPresets(prs);
      setProviders(provs);
      setUsers(usrs);
      setRoles(rls);
      setSysSettings(sys);
      setAuditLogs(logs);
      if (!grantUserId && usrs.length > 0) setGrantUserId(usrs[0].id);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const saveLlmSettings = async (summary = "Admin live update") => {
    await apiFetch("/api/admin/llm-settings", {
      method: "PUT",
      body: JSON.stringify({ config: llmCfg, summary }),
    });
    setMsg(lang === "fa" ? "تنظیمات بدون ری‌استارت اعمال شد." : "Live LLM settings updated.");
    loadAll();
  };

  const handleImportJson = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    f.text().then((txt) => {
      try {
        const parsed = JSON.parse(txt);
        setLlmCfg(parsed);
        setMsg(lang === "fa" ? "فایل JSON بارگذاری شد؛ برای اعمال ذخیره کنید." : "JSON loaded; click Save to apply.");
      } catch {
        setMsg("Invalid JSON");
      }
    });
  };

  return (
    <div className="p-4 md:p-6 space-y-5 max-w-6xl mx-auto">
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-3">
        {[
          { id: "status", label: lang === "fa" ? "وضعیت زنده و آمار" : "Live Status", icon: Activity },
          { id: "llm", label: lang === "fa" ? "تنظیمات زنده LLM" : "LLM Settings", icon: Sliders },
          { id: "providers", label: lang === "fa" ? "موتورهای استنتاج" : "Providers", icon: Server },
          { id: "users", label: lang === "fa" ? "کاربران و سهمیه" : "Users & Quota", icon: Users },
          { id: "copilot", label: t.adminCopilot, icon: Bot },
          { id: "logs", label: lang === "fa" ? "لاگ ممیزی" : "Audit Logs", icon: Shield },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              onClick={() => setTab(item.id as any)}
              className={`px-3 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 ${
                tab === item.id ? "bg-indigo-600 text-white" : "bg-slate-900 border border-slate-800 text-slate-300"
              }`}
            >
              <Icon className="w-3.5 h-3.5" /> {item.label}
            </button>
          );
        })}
      </div>

      {msg && <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-xl px-3 py-2">{msg}</div>}

      {tab === "status" && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800">
              <div className="text-slate-400">Active / Queued</div>
              <div className="text-xl font-bold text-indigo-300 mt-1">
                {liveStatus?.active_requests ?? 0} / {liveStatus?.queued_requests ?? 0}
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800">
              <div className="text-slate-400">Avg Tok/s</div>
              <div className="text-xl font-bold text-emerald-300 mt-1">{liveStatus?.avg_tokens_per_sec ?? 0}</div>
            </div>
            <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800">
              <div className="text-slate-400">Total Requests</div>
              <div className="text-xl font-bold text-slate-100 mt-1">{analytics?.total_requests ?? 0}</div>
            </div>
            <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800">
              <div className="text-slate-400">Total Output Tokens</div>
              <div className="text-xl font-bold text-amber-300 mt-1">{analytics?.total_tokens_out ?? 0}</div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              onClick={async () => {
                const res = await apiFetch("/api/admin/backup", { method: "POST" });
                setMsg(`Backup created: ${res.filename}`);
              }}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs text-white flex items-center gap-1.5"
            >
              <HardDrive className="w-4 h-4" /> {lang === "fa" ? "پشتیبان‌گیری آنی از ./data" : "Create ./data Backup"}
            </button>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 space-y-2 text-xs">
            <div className="font-bold text-slate-200">Providers Health & Loaded Models</div>
            {liveStatus?.providers?.map((p: any) => (
              <div key={p.provider_name} className="p-2.5 rounded-xl bg-slate-950 border border-slate-800 flex justify-between">
                <span>
                  <span className={p.ok ? "text-emerald-400" : "text-rose-400"}>●</span> {p.provider_name} ({p.provider_type})
                </span>
                <span className="text-slate-400">{p.message} • {p.models_count} models • {p.latency_ms}ms</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "llm" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4 text-xs">
            <div className="flex flex-wrap justify-between items-center gap-2">
              <span className="font-bold text-sm text-indigo-300">{lang === "fa" ? "تنظیمات Live مدل" : "Live LLM Parameters"}</span>
              <div className="flex gap-2">
                <button
                  onClick={() => {
                    const blob = new Blob([JSON.stringify(llmCfg, null, 2)], { type: "application/json" });
                    const a = document.createElement("a");
                    a.href = URL.createObjectURL(blob);
                    a.download = "hamtachat-llm-settings.json";
                    a.click();
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 flex items-center gap-1"
                >
                  <Download className="w-3.5 h-3.5" /> JSON
                </button>
                <label className="cursor-pointer px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 flex items-center gap-1">
                  <Upload className="w-3.5 h-3.5" /> Import
                  <input type="file" accept=".json" className="hidden" onChange={handleImportJson} />
                </label>
              </div>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
              {[
                { key: "default_model", label: "Default Model", type: "text" },
                { key: "temperature", label: "Temperature", type: "number", step: "0.05" },
                { key: "top_p", label: "Top P", type: "number", step: "0.05" },
                { key: "top_k", label: "Top K", type: "number", step: "1" },
                { key: "min_p", label: "Min P", type: "number", step: "0.01" },
                { key: "repeat_penalty", label: "Repeat Penalty", type: "number", step: "0.05" },
                { key: "num_ctx", label: "Context (num_ctx)", type: "number", step: "512" },
                { key: "max_tokens", label: "Max Tokens", type: "number", step: "128" },
                { key: "max_concurrency", label: "Max Concurrency", type: "number", step: "1" },
              ].map((f) => (
                <div key={f.key}>
                  <label className="block text-slate-400 mb-1">{f.label}</label>
                  <input
                    type={f.type}
                    step={f.step}
                    value={llmCfg[f.key] ?? ""}
                    onChange={(e) =>
                      setLlmCfg({
                        ...llmCfg,
                        [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value,
                      })
                    }
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
                  />
                </div>
              ))}
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Global System Prompt</label>
              <textarea
                rows={3}
                value={llmCfg.global_system_prompt || ""}
                onChange={(e) => setLlmCfg({ ...llmCfg, global_system_prompt: e.target.value })}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 p-2.5"
              />
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => saveLlmSettings("Manual admin save")}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-medium flex items-center gap-1.5"
              >
                <Save className="w-4 h-4" /> {lang === "fa" ? "ذخیره و اعمال زنده" : "Save Live"}
              </button>
              {presets.map((pr) => (
                <button
                  key={pr.id}
                  onClick={() => setLlmCfg(pr.config_json)}
                  className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700"
                >
                  Preset: {pr.name}
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 space-y-2 text-xs">
            <div className="font-bold text-amber-300">{lang === "fa" ? "تاریخچه نسخه‌ها (Rollback)" : "Versions & Rollback"}</div>
            {versions.map((v) => (
              <div key={v.id} className="p-2.5 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between gap-2">
                <div>
                  <div className="font-semibold">
                    v{v.version_num} {v.is_active && <span className="text-emerald-400">(ACTIVE)</span>}
                  </div>
                  <div className="text-slate-400">{v.summary}</div>
                </div>
                {!v.is_active && (
                  <button
                    onClick={async () => {
                      await apiFetch(`/api/admin/llm-settings/rollback/${v.version_num}`, { method: "POST" });
                      loadAll();
                    }}
                    className="px-2 py-1 rounded bg-amber-600/20 text-amber-300 flex items-center gap-1"
                  >
                    <RotateCcw className="w-3 h-3" /> Rollback
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "providers" && (
        <div className="space-y-4 text-xs">
          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 flex flex-wrap gap-2 items-end">
            <div>
              <label className="block text-slate-400 mb-1">Name</label>
              <input value={pName} onChange={(e) => setPName(e.target.value)} placeholder="My Ollama" className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Type</label>
              <select value={pType} onChange={(e) => setPType(e.target.value as any)} className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5">
                <option value="ollama">ollama</option>
                <option value="vllm">vllm</option>
                <option value="mock">mock</option>
              </select>
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Base URL</label>
              <input value={pUrl} onChange={(e) => setPUrl(e.target.value)} className="w-56 rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Default Model</label>
              <input value={pModel} onChange={(e) => setPModel(e.target.value)} className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5" />
            </div>
            <button
              onClick={async () => {
                if (!pName.trim()) return;
                await apiFetch("/api/admin/providers", {
                  method: "POST",
                  body: JSON.stringify({ name: pName, provider_type: pType, base_url: pUrl, default_model: pModel, is_enabled: true }),
                });
                setPName("");
                loadAll();
              }}
              className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white"
            >
              Add Provider
            </button>
          </div>

          <div className="space-y-2">
            {providers.map((p) => (
              <div key={p.id} className="p-3 rounded-xl bg-slate-900 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-indigo-300">{p.name}</span> ({p.provider_type}) — <span className="font-mono text-slate-400">{p.base_url}</span> • priority {p.priority}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={async () => {
                      const res = await apiFetch(`/api/admin/providers/${p.id}/test`, { method: "POST" });
                      setMsg(`${p.name}: ${res.ok ? "OK" : "FAIL"} (${res.message})`);
                    }}
                    className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700"
                  >
                    Test Connection
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "users" && (
        <div className="space-y-5 text-xs">
          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 flex flex-wrap items-center gap-3">
            <span className="font-bold text-slate-200">Registration:</span>
            <select
              value={sysSettings.registration_mode || "open"}
              onChange={async (e) => {
                await apiFetch("/api/admin/system-settings", {
                  method: "PATCH",
                  body: JSON.stringify({ registration_mode: e.target.value }),
                });
                loadAll();
              }}
              className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
            >
              <option value="open">open</option>
              <option value="invite_only">invite_only</option>
              <option value="closed">closed</option>
            </select>
            <span className="font-bold text-slate-200">Timezone:</span>
            <input
              value={sysSettings.timezone || "Asia/Tehran"}
              onChange={(e) => setSysSettings({ ...sysSettings, timezone: e.target.value })}
              className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 w-36"
            />
            <button
              onClick={async () => {
                await apiFetch("/api/admin/system-settings", {
                  method: "PATCH",
                  body: JSON.stringify({ timezone: sysSettings.timezone }),
                });
                setMsg("System settings saved.");
              }}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white"
            >
              Save TZ
            </button>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 flex flex-wrap items-center gap-3">
            <Coins className="w-4 h-4 text-amber-400" />
            <span className="font-bold text-amber-300">{lang === "fa" ? "هدیه اعتبار انرژی" : "Grant Energy Credits"}</span>
            <select
              value={grantUserId}
              onChange={(e) => setGrantUserId(Number(e.target.value))}
              className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
            >
              {users.map((u) => (
                <option key={u.id} value={u.id}>{u.username}</option>
              ))}
            </select>
            <input
              type="number"
              value={grantDelta}
              onChange={(e) => setGrantDelta(Number(e.target.value))}
              className="w-24 rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
            />
            <button
              onClick={async () => {
                await apiFetch("/api/admin/quota/grant", {
                  method: "POST",
                  body: JSON.stringify({ user_id: grantUserId, delta: grantDelta, reason: "Admin gift" }),
                });
                setMsg("Credits granted.");
                loadAll();
              }}
              className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white"
            >
              Grant
            </button>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 space-y-2">
            <div className="font-bold text-indigo-300">Roles</div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
              {roles.map((r) => (
                <div key={r.id} className="p-3 rounded-xl bg-slate-950 border border-slate-800">
                  <div className="font-bold">{r.display_name}</div>
                  <div className="text-slate-400 mt-1">
                    Daily msgs: {r.daily_message_limit < 0 ? "∞" : r.daily_message_limit} • Energy: {r.daily_credit_budget < 0 ? "∞" : r.daily_credit_budget}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 space-y-2">
            <div className="font-bold text-indigo-300">Users ({users.length})</div>
            {users.map((u) => (
              <div key={u.id} className="p-2.5 rounded-xl bg-slate-950 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold">{u.username}</span> • {u.role_display} • Bonus: {u.bonus_credits} • {u.is_active ? "Active" : "Disabled"}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={async () => {
                      await apiFetch(`/api/admin/users/${u.id}/force-logout`, { method: "POST" });
                      setMsg(`Force logged out ${u.username}`);
                    }}
                    className="px-2 py-1 rounded bg-rose-600/20 text-rose-300"
                  >
                    Force Logout
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "copilot" && (
        <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4 text-xs">
          <div className="flex items-center gap-2 font-bold text-sm text-indigo-300">
            <Bot className="w-5 h-5" />
            <span>{t.adminCopilot}</span>
          </div>
          <p className="text-slate-400">
            {lang === "fa"
              ? "مثال: «سهمیه سطح ۲ را ۲۰ کن و temperature را روی 0.35 بگذار»"
              : "Example: \"set level2 daily limit to 20 and temperature to 0.35\""}
          </p>
          <div className="flex gap-2">
            <input
              value={copilotText}
              onChange={(e) => setCopilotText(e.target.value)}
              placeholder={lang === "fa" ? "دستور مدیریتی خود را به زبان طبیعی بنویسید..." : "Enter natural language admin instruction..."}
              className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm"
            />
            <button
              onClick={async () => {
                const res = await apiFetch("/api/admin/copilot/propose", {
                  method: "POST",
                  body: JSON.stringify({ instruction: copilotText }),
                });
                setProposal(res);
              }}
              className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-medium"
            >
              {t.propose}
            </button>
          </div>
          {proposal && (
            <div className="p-4 rounded-xl bg-slate-950 border border-slate-700 space-y-3">
              {!proposal.understood ? (
                <div className="text-amber-300">{proposal.message}</div>
              ) : (
                <>
                  <div className="font-bold text-emerald-300">Proposed Changes (Diff):</div>
                  {proposal.diff?.map((d: any, i: number) => (
                    <div key={i} className="p-2 rounded bg-slate-900 flex justify-between">
                      <span>{lang === "fa" ? d.description_fa : d.description_en}</span>
                      <span className="font-mono text-amber-300">
                        {String(d.before)} → {String(d.after)}
                      </span>
                    </div>
                  ))}
                  <button
                    onClick={async () => {
                      await apiFetch("/api/admin/copilot/execute", {
                        method: "POST",
                        body: JSON.stringify({ proposal_id: proposal.proposal_id }),
                      });
                      setProposal(null);
                      setCopilotText("");
                      setMsg(lang === "fa" ? "تغییرات اعمال و در Audit Log ثبت شد." : "Changes applied and logged.");
                      loadAll();
                    }}
                    className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-medium"
                  >
                    {t.confirmApply}
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "logs" && (
        <div className="rounded-2xl bg-slate-900 border border-slate-800 p-4 space-y-2 text-xs">
          {auditLogs.map((lg) => (
            <div key={lg.id} className="p-2.5 rounded-xl bg-slate-950 border border-slate-800 flex justify-between gap-2">
              <span>
                <span className="font-mono text-indigo-300">{lg.action}</span> ({lg.target_type}:{lg.target_id})
              </span>
              <span className="text-slate-400">{formatLocalDate(lg.created_at, lang)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
