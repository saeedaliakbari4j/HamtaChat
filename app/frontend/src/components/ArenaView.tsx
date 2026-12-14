import React, { useEffect, useState } from "react";
import { Award, Swords, Trophy } from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang } from "../lib/i18n";
import { MarkdownRenderer } from "./MarkdownRenderer";

export const ArenaView: React.FC<{ models: any[]; lang: Lang }> = ({ models, lang }) => {
  const [prompt, setPrompt] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [match, setMatch] = useState<any>(null);
  const [leaderboard, setLeaderboard] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [voted, setVoted] = useState(false);

  const loadLeaderboard = () => {
    apiFetch("/api/arena/leaderboard").then(setLeaderboard).catch(() => {});
  };

  useEffect(() => {
    loadLeaderboard();
    if (models.length >= 2 && selected.length === 0) {
      setSelected([models[0].model, models[1].model]);
    }
  }, [models]);

  const toggleModel = (mName: string) => {
    setSelected((prev) => {
      if (prev.includes(mName)) return prev.filter((x) => x !== mName);
      if (prev.length >= 4) return prev;
      return [...prev, mName];
    });
  };

  const runBattle = async () => {
    if (!prompt.trim() || selected.length < 2) return;
    setLoading(true);
    setVoted(false);
    try {
      const targets = selected.map((mName) => {
        const found = models.find((m) => m.model === mName);
        return { model: mName, provider_name: found?.provider_name || "" };
      });
      const res = await apiFetch("/api/arena/run", {
        method: "POST",
        body: JSON.stringify({ prompt, targets }),
      });
      setMatch(res);
    } finally {
      setLoading(false);
    }
  };

  const vote = async (winnerModel: string | null, isTie = false) => {
    if (!match) return;
    await apiFetch("/api/arena/vote", {
      method: "POST",
      body: JSON.stringify({ match_id: match.match_id, winner_model: winnerModel, is_tie: isTie }),
    });
    setVoted(true);
    loadLeaderboard();
  };

  return (
    <div className="p-4 md:p-6 space-y-6 max-w-6xl mx-auto">
      <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4">
        <div className="flex items-center gap-2 text-lg font-bold text-indigo-300">
          <Swords className="w-5 h-5" />
          <span>{lang === "fa" ? "آرنای مقایسه همزمان مدل‌ها" : "Multi-Model Arena"}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {models.map((m) => (
            <button
              key={`${m.provider_name}-${m.model}`}
              onClick={() => toggleModel(m.model)}
              className={`px-3 py-1.5 rounded-xl text-xs border transition ${
                selected.includes(m.model)
                  ? "bg-indigo-600 border-indigo-400 text-white"
                  : "bg-slate-950 border-slate-700 text-slate-300"
              }`}
            >
              {m.model}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <textarea
            rows={2}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={lang === "fa" ? "یک سؤال برای مقایسه همزمان ۲ تا ۴ مدل بنویسید..." : "Enter a prompt to test 2-4 models side-by-side..."}
            className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
          />
          <button
            onClick={runBattle}
            disabled={loading || selected.length < 2}
            className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-sm font-medium disabled:opacity-50"
          >
            {loading ? "..." : lang === "fa" ? "شروع نبرد" : "Battle"}
          </button>
        </div>
      </div>

      {match && (
        <div className="space-y-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {match.responses.map((r: any) => (
              <div key={r.model} className="rounded-2xl bg-slate-900 border border-slate-800 p-4 flex flex-col justify-between gap-3">
                <div>
                  <div className="flex items-center justify-between border-b border-slate-800 pb-2 mb-3 text-xs">
                    <span className="font-bold text-indigo-300">{r.model}</span>
                    <span className="text-slate-400">{r.latency_ms} ms • {r.tokens_out} tok</span>
                  </div>
                  {r.error ? (
                    <div className="text-xs text-rose-400">{r.error}</div>
                  ) : (
                    <MarkdownRenderer content={r.content} />
                  )}
                </div>
                {!voted && (
                  <button
                    onClick={() => vote(r.model, false)}
                    className="w-full py-2 rounded-xl bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-300 text-xs font-medium flex items-center justify-center gap-1.5"
                  >
                    <Award className="w-4 h-4" />
                    {lang === "fa" ? `انتخاب ${r.model} به عنوان برنده` : `Vote ${r.model} Best`}
                  </button>
                )}
              </div>
            ))}
          </div>
          {!voted && (
            <button
              onClick={() => vote(null, true)}
              className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs"
            >
              {lang === "fa" ? "مساوی (Tie)" : "Declare Tie"}
            </button>
          )}
        </div>
      )}

      <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5">
        <div className="flex items-center gap-2 font-bold text-amber-300 mb-3">
          <Trophy className="w-5 h-5" />
          <span>{lang === "fa" ? "جدول رتبه‌بندی Elo" : "Elo Leaderboard"}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-start">
            <thead className="text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2 text-start">Model</th>
                <th className="py-2 text-start">Elo</th>
                <th className="py-2 text-start">Wins</th>
                <th className="py-2 text-start">Losses</th>
                <th className="py-2 text-start">Ties</th>
              </tr>
            </thead>
            <tbody>
              {leaderboard.map((row) => (
                <tr key={row.model_key} className="border-b border-slate-800/60">
                  <td className="py-2 font-medium text-indigo-300">{row.model_key}</td>
                  <td className="py-2 font-mono">{row.elo_rating}</td>
                  <td className="py-2 text-emerald-400">{row.wins}</td>
                  <td className="py-2 text-rose-400">{row.losses}</td>
                  <td className="py-2 text-slate-400">{row.ties}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
