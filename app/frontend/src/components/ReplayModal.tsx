import React, { useState } from "react";
import { History, Play, X } from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang } from "../lib/i18n";

interface ReplayModalProps {
  conversationId: number;
  models: any[];
  lang: Lang;
  onClose: () => void;
}

export const ReplayModal: React.FC<ReplayModalProps> = ({
  conversationId,
  models,
  lang,
  onClose,
}) => {
  const [targetModel, setTargetModel] = useState(models[0]?.model || "hamta-offline-coder");
  const [temperature, setTemperature] = useState(0.2);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState("");

  const runReplay = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiFetch(`/api/conversations/${conversationId}/replay`, {
        method: "POST",
        body: JSON.stringify({ target_model: targetModel, temperature }),
      });
      setResult(data);
    } catch (e: any) {
      setError(e?.message || "Replay failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[88vh] overflow-y-auto rounded-2xl bg-slate-900 border border-slate-700 p-5 space-y-4">
        <div className="flex items-center justify-between border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2 font-bold text-amber-300">
            <History className="w-5 h-5" />
            <span>{lang === "fa" ? "سفر در زمان و بازپخش با مدل دیگر" : "Time-Travel & Replay"}</span>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-800">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            value={targetModel}
            onChange={(e) => setTargetModel(e.target.value)}
            className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-xs"
          >
            {models.map((m) => (
              <option key={`${m.provider_name}-${m.model}`} value={m.model}>
                {m.model} ({m.provider_name})
              </option>
            ))}
          </select>
          <label className="text-xs text-slate-300 flex items-center gap-2">
            Temp:
            <input
              type="number"
              step="0.1"
              min="0"
              max="2"
              value={temperature}
              onChange={(e) => setTemperature(Number(e.target.value))}
              className="w-20 rounded-lg bg-slate-950 border border-slate-700 px-2 py-1 text-xs"
            />
          </label>
          <button
            onClick={runReplay}
            disabled={loading}
            className="px-4 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-white text-xs font-medium flex items-center gap-1.5 disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {loading ? "..." : lang === "fa" ? "اجرای بازپخش" : "Run Replay"}
          </button>
        </div>

        {error && <div className="text-xs text-rose-400">{error}</div>}

        {result?.turns?.map((t: any) => (
          <div key={t.turn} className="rounded-xl border border-slate-800 bg-slate-950 p-3 space-y-2 text-xs">
            <div className="font-semibold text-indigo-300">Turn #{t.turn}: {t.prompt}</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="p-2.5 rounded-lg bg-slate-900 border border-slate-800">
                <div className="text-[11px] text-slate-400 mb-1">{lang === "fa" ? "پاسخ اصلی" : "Original"}</div>
                <div className="whitespace-pre-wrap">{t.original_response}</div>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-900 border border-amber-500/40">
                <div className="text-[11px] text-amber-300 mb-1">Replay ({t.target_model})</div>
                <div className="whitespace-pre-wrap">{t.replayed_response}</div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
