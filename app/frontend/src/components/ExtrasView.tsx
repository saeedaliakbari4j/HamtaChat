import React, { useEffect, useState } from "react";
import { BookMarked, Brain, Calculator, Plus, Trash2 } from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang } from "../lib/i18n";

export const ExtrasView: React.FC<{
  lang: Lang;
  onUsePrompt: (text: string) => void;
}> = ({ lang, onUsePrompt }) => {
  const [prompts, setPrompts] = useState<any[]>([]);
  const [memories, setMemories] = useState<any[]>([]);
  const [pTitle, setPTitle] = useState("");
  const [pContent, setPContent] = useState("");
  const [memText, setMemText] = useState("");
  const [calcExpr, setCalcExpr] = useState("(128 * 4) / 2");
  const [toolOut, setToolOut] = useState("");

  const load = () => {
    apiFetch<any[]>("/api/prompts").then(setPrompts).catch(() => {});
    apiFetch<any[]>("/api/memories").then(setMemories).catch(() => {});
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="p-4 md:p-6 space-y-6 max-w-6xl mx-auto">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Prompt Library */}
        <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4">
          <div className="flex items-center gap-2 font-bold text-indigo-300">
            <BookMarked className="w-5 h-5" />
            <span>{lang === "fa" ? "کتابخانه پرامپت" : "Prompt Library"}</span>
          </div>
          <div className="space-y-2">
            <input
              value={pTitle}
              onChange={(e) => setPTitle(e.target.value)}
              placeholder={lang === "fa" ? "عنوان پرامپت" : "Prompt title"}
              className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs"
            />
            <textarea
              rows={2}
              value={pContent}
              onChange={(e) => setPContent(e.target.value)}
              placeholder={lang === "fa" ? "متن پرامپت..." : "Prompt content..."}
              className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs"
            />
            <button
              onClick={async () => {
                if (!pTitle.trim() || !pContent.trim()) return;
                await apiFetch("/api/prompts", {
                  method: "POST",
                  body: JSON.stringify({ title: pTitle, content: pContent }),
                });
                setPTitle("");
                setPContent("");
                load();
              }}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs flex items-center gap-1"
            >
              <Plus className="w-3.5 h-3.5" /> {lang === "fa" ? "افزودن پرامپت" : "Add Prompt"}
            </button>
          </div>
          <div className="space-y-2 max-h-72 overflow-y-auto">
            {prompts.map((p) => (
              <div key={p.id} className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-indigo-300">{p.title}</span>
                  <div className="flex gap-1.5">
                    <button
                      onClick={() => onUsePrompt(p.content)}
                      className="px-2 py-1 rounded bg-indigo-600/20 text-indigo-300 hover:bg-indigo-600/30"
                    >
                      {lang === "fa" ? "استفاده در چت" : "Use"}
                    </button>
                    {p.mine && (
                      <button
                        onClick={async () => {
                          await apiFetch(`/api/prompts/${p.id}`, { method: "DELETE" });
                          load();
                        }}
                        className="p-1 text-rose-400"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
                <p className="text-slate-400 whitespace-pre-wrap">{p.content}</p>
              </div>
            ))}
          </div>
        </div>

        {/* User Long-term Memory + Sandboxed Tool Quick Test */}
        <div className="space-y-6">
          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4">
            <div className="flex items-center gap-2 font-bold text-emerald-300">
              <Brain className="w-5 h-5" />
              <span>{lang === "fa" ? "حافظه بلندمدت کاربر" : "Long-Term User Memory"}</span>
            </div>
            <div className="flex gap-2">
              <input
                value={memText}
                onChange={(e) => setMemText(e.target.value)}
                placeholder={lang === "fa" ? "مثلاً: من با FastAPI و تایپ‌اسکریپت کار می‌کنم" : "e.g., I prefer concise Python 3.12 code"}
                className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs"
              />
              <button
                onClick={async () => {
                  if (!memText.trim()) return;
                  await apiFetch("/api/memories", {
                    method: "POST",
                    body: JSON.stringify({ content: memText }),
                  });
                  setMemText("");
                  load();
                }}
                className="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-xs"
              >
                {lang === "fa" ? "ذخیره" : "Save"}
              </button>
            </div>
            <div className="space-y-2 max-h-48 overflow-y-auto">
              {memories.map((m) => (
                <div key={m.id} className="p-2.5 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between text-xs">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={m.is_active}
                      onChange={async () => {
                        await apiFetch(`/api/memories/${m.id}`, {
                          method: "PATCH",
                          body: JSON.stringify({ is_active: !m.is_active }),
                        });
                        load();
                      }}
                    />
                    <span className={m.is_active ? "text-slate-200" : "line-through text-slate-500"}>{m.content}</span>
                  </label>
                  <button
                    onClick={async () => {
                      await apiFetch(`/api/memories/${m.id}`, { method: "DELETE" });
                      load();
                    }}
                    className="p-1 text-rose-400"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-3">
            <div className="flex items-center gap-2 font-bold text-amber-300">
              <Calculator className="w-5 h-5" />
              <span>{lang === "fa" ? "تست ابزار ماشین‌حساب امن (AST)" : "Safe Calculator Tool Test"}</span>
            </div>
            <div className="flex gap-2">
              <input
                value={calcExpr}
                onChange={(e) => setCalcExpr(e.target.value)}
                className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs font-mono"
              />
              <button
                onClick={async () => {
                  const res = await apiFetch("/api/tools/test", {
                    method: "POST",
                    body: JSON.stringify({ name: "calculator", arguments: { expression: calcExpr } }),
                  });
                  setToolOut(JSON.stringify(res));
                }}
                className="px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-500 text-xs"
              >
                Run
              </button>
            </div>
            {toolOut && <pre className="text-xs bg-slate-950 p-2 rounded-lg text-emerald-300">{toolOut}</pre>}
          </div>
        </div>
      </div>
    </div>
  );
};
