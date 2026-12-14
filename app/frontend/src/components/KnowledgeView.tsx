import React, { useEffect, useState } from "react";
import { Database, Download, Package, Search, Trash2, Upload } from "lucide-react";
import { apiFetch, getCookie } from "../lib/api";
import { Lang } from "../lib/i18n";

export const KnowledgeView: React.FC<{ lang: Lang; canUpload: boolean }> = ({ lang, canUpload }) => {
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [packName, setPackName] = useState("airgapped-pack");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<any[]>([]);
  const [msg, setMsg] = useState("");

  const loadDocs = () => {
    apiFetch<any[]>("/api/rag/documents").then(setDocs).catch(() => {});
  };

  useEffect(() => {
    loadDocs();
  }, []);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    setMsg("");
    const resp = await fetch("/api/rag/documents", {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": getCookie("hc_csrf_token") },
      body: fd,
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      setMsg(err.detail || "Upload failed");
      return;
    }
    loadDocs();
    setMsg(lang === "fa" ? "سند با موفقیت نمایه‌سازی شد." : "Document indexed successfully.");
  };

  const handleImportPack = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    const resp = await fetch("/api/rag/packs/import", {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": getCookie("hc_csrf_token") },
      body: fd,
    });
    const d = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setMsg(d.detail || "Pack import failed");
      return;
    }
    loadDocs();
    setMsg(
      lang === "fa"
        ? `بسته دانش با ${d.imported_documents} سند وارد شد.`
        : `Imported ${d.imported_documents} documents from signed .hpack.`
    );
  };

  const handleExportPack = async () => {
    if (selectedIds.length === 0) return;
    const resp = await fetch("/api/rag/packs/export", {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": getCookie("hc_csrf_token"),
      },
      body: JSON.stringify({ pack_name: packName, document_ids: selectedIds }),
    });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${packName}.hpack`;
    a.click();
  };

  const runSearch = async () => {
    if (!query.trim()) return;
    const res = await apiFetch("/api/rag/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k: 5 }),
    });
    setHits(res.results || []);
  };

  return (
    <div className="p-4 md:p-6 space-y-6 max-w-6xl mx-auto">
      <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-lg font-bold text-indigo-300">
            <Database className="w-5 h-5" />
            <span>{lang === "fa" ? "پایگاه دانش آفلاین و بسته‌های ایزوله (.hpack)" : "Offline RAG & Air-Gapped Knowledge Packs"}</span>
          </div>
          {canUpload && (
            <div className="flex flex-wrap gap-2">
              <label className="cursor-pointer px-3 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-medium flex items-center gap-1.5">
                <Upload className="w-3.5 h-3.5" />
                {lang === "fa" ? "آپلود PDF/DOCX/MD/TXT" : "Upload Document"}
                <input type="file" className="hidden" onChange={handleUpload} />
              </label>
              <label className="cursor-pointer px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1.5">
                <Package className="w-3.5 h-3.5" />
                {lang === "fa" ? "وارد کردن بسته .hpack" : "Import .hpack"}
                <input type="file" accept=".hpack,.zip" className="hidden" onChange={handleImportPack} />
              </label>
            </div>
          )}
        </div>

        {msg && <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-3 py-2">{msg}</div>}

        <div className="space-y-2">
          {docs.map((d) => (
            <div key={d.id} className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between gap-3 text-xs">
              <label className="flex items-center gap-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={selectedIds.includes(d.id)}
                  onChange={() =>
                    setSelectedIds((prev) => (prev.includes(d.id) ? prev.filter((x) => x !== d.id) : [...prev, d.id]))
                  }
                />
                <span className="font-semibold text-slate-200">{d.filename}</span>
                <span className="text-slate-400">({d.chunk_count} chunks)</span>
              </label>
              <button
                onClick={async () => {
                  await apiFetch(`/api/rag/documents/${d.id}`, { method: "DELETE" });
                  loadDocs();
                }}
                className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-400"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
        </div>

        {selectedIds.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800">
            <input
              value={packName}
              onChange={(e) => setPackName(e.target.value)}
              className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs"
            />
            <button
              onClick={handleExportPack}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs text-white flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5" />
              {lang === "fa" ? "خروجی بسته امضاشده .hpack" : "Export Signed .hpack"}
            </button>
          </div>
        )}
      </div>

      <div className="rounded-2xl bg-slate-900 border border-slate-800 p-5 space-y-3">
        <div className="flex gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={lang === "fa" ? "تست جستجوی ترکیبی (BM25 + Vector)..." : "Test Hybrid Search (BM25 + Vector)..."}
            className="flex-1 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm"
          />
          <button
            onClick={runSearch}
            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs flex items-center gap-1.5"
          >
            <Search className="w-4 h-4" /> {lang === "fa" ? "جستجو" : "Search"}
          </button>
        </div>
        <div className="space-y-2">
          {hits.map((h) => (
            <div key={h.chunk_id} className="p-3 rounded-xl bg-slate-950 border border-slate-800 text-xs space-y-1">
              <div className="flex justify-between text-indigo-300 font-semibold">
                <span>{h.filename} (chunk #{h.chunk_id})</span>
                <span>score: {h.score} (BM25: {h.bm25_score}, Vec: {h.vector_score})</span>
              </div>
              <p className="text-slate-300">{h.content}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
