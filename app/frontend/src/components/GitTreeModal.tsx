import React, { useEffect, useState } from "react";
import { GitBranch, GitMerge, Split, X } from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang } from "../lib/i18n";

interface GitTreeModalProps {
  conversationId: number;
  lang: Lang;
  onClose: () => void;
  onBranchChanged: () => void;
}

export const GitTreeModal: React.FC<GitTreeModalProps> = ({
  conversationId,
  lang,
  onClose,
  onBranchChanged,
}) => {
  const [tree, setTree] = useState<any>(null);
  const [leftLeaf, setLeftLeaf] = useState<number>(0);
  const [rightLeaf, setRightLeaf] = useState<number>(0);
  const [diff, setDiff] = useState<any>(null);
  const [branchName, setBranchName] = useState("experiment-1");
  const [msg, setMsg] = useState("");

  const loadTree = async () => {
    const data = await apiFetch(`/api/conversations/${conversationId}/tree`);
    setTree(data);
    if (data.branches?.length >= 1 && !leftLeaf) {
      setLeftLeaf(data.branches[0].leaf_message_id);
      setRightLeaf(data.branches[data.branches.length - 1].leaf_message_id);
    }
  };

  useEffect(() => {
    loadTree().catch(() => {});
  }, [conversationId]);

  const handleSwitch = async (leafId: number) => {
    await apiFetch(`/api/conversations/${conversationId}/switch-branch`, {
      method: "POST",
      body: JSON.stringify({ leaf_message_id: leafId }),
    });
    onBranchChanged();
    await loadTree();
    setMsg(lang === "fa" ? "شاخه فعال تغییر کرد." : "Active branch switched.");
  };

  const handleFork = async (nodeId: number) => {
    await apiFetch(`/api/conversations/${conversationId}/fork`, {
      method: "POST",
      body: JSON.stringify({ message_id: nodeId, branch_name: branchName || "branch" }),
    });
    onBranchChanged();
    await loadTree();
    setMsg(lang === "fa" ? "شاخه جدید ساخته شد." : "Branch forked.");
  };

  const handleDiff = async () => {
    if (!leftLeaf || !rightLeaf) return;
    const d = await apiFetch(
      `/api/conversations/${conversationId}/diff?left_leaf_id=${leftLeaf}&right_leaf_id=${rightLeaf}`
    );
    setDiff(d);
  };

  const handleMerge = async () => {
    if (!leftLeaf || !rightLeaf || leftLeaf === rightLeaf) return;
    await apiFetch(`/api/conversations/${conversationId}/merge`, {
      method: "POST",
      body: JSON.stringify({ source_leaf_id: rightLeaf, target_leaf_id: leftLeaf }),
    });
    onBranchChanged();
    await loadTree();
    setMsg(lang === "fa" ? "شاخه‌ها ادغام شدند." : "Branches merged.");
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
      <div className="w-full max-w-4xl max-h-[88vh] overflow-y-auto rounded-2xl bg-slate-900 border border-slate-700 p-5 space-y-4">
        <div className="flex items-center justify-between border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2 font-bold text-indigo-300">
            <GitBranch className="w-5 h-5" />
            <span>{lang === "fa" ? "گیت گفتگو (شاخه‌بندی، مقایسه و ادغام)" : "Conversation Git (Tree, Diff & Merge)"}</span>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-800">
            <X className="w-5 h-5" />
          </button>
        </div>

        {msg && <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-lg px-3 py-2">{msg}</div>}

        <div className="flex flex-wrap items-center gap-2">
          <input
            value={branchName}
            onChange={(e) => setBranchName(e.target.value)}
            placeholder="branch-name"
            className="rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs"
          />
          <span className="text-xs text-slate-400">
            {lang === "fa" ? "نام شاخه برای Fork روی هر پیام" : "Branch name when forking a node"}
          </span>
        </div>

        <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
          {tree?.nodes?.map((n: any) => {
            const isLeaf = tree.branches?.some((b: any) => b.leaf_message_id === n.id);
            const isActive = tree.active_leaf_message_id === n.id;
            return (
              <div
                key={n.id}
                className={`p-2.5 rounded-xl border text-xs flex items-center justify-between gap-3 ${
                  isActive ? "bg-indigo-950/50 border-indigo-500" : "bg-slate-950/60 border-slate-800"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-[11px] text-slate-400">
                    <span className="font-mono text-indigo-400">#{n.id}</span>
                    <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">{n.branch_name}</span>
                    <span>{n.role}</span>
                    {n.parent_id && <span>← #{n.parent_id}</span>}
                    {isActive && <span className="text-emerald-400 font-semibold">ACTIVE</span>}
                  </div>
                  <p className="truncate text-slate-200 mt-1">{n.content}</p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    onClick={() => handleFork(n.id)}
                    className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 flex items-center gap-1"
                  >
                    <Split className="w-3 h-3" /> Fork
                  </button>
                  {isLeaf && !isActive && (
                    <button
                      onClick={() => handleSwitch(n.id)}
                      className="px-2 py-1 rounded bg-indigo-600 hover:bg-indigo-500 text-white"
                    >
                      {lang === "fa" ? "فعال‌سازی" : "Checkout"}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {tree?.branches?.length >= 2 && (
          <div className="border-t border-slate-800 pt-3 space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={leftLeaf}
                onChange={(e) => setLeftLeaf(Number(e.target.value))}
                className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
              >
                {tree.branches.map((b: any) => (
                  <option key={b.leaf_message_id} value={b.leaf_message_id}>
                    #{b.leaf_message_id} ({b.branch_name})
                  </option>
                ))}
              </select>
              <span>vs</span>
              <select
                value={rightLeaf}
                onChange={(e) => setRightLeaf(Number(e.target.value))}
                className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
              >
                {tree.branches.map((b: any) => (
                  <option key={b.leaf_message_id} value={b.leaf_message_id}>
                    #{b.leaf_message_id} ({b.branch_name})
                  </option>
                ))}
              </select>
              <button onClick={handleDiff} className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700">
                Diff
              </button>
              <button
                onClick={handleMerge}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white flex items-center gap-1"
              >
                <GitMerge className="w-3.5 h-3.5" /> Merge
              </button>
            </div>
            {diff && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 space-y-1.5">
                  <div className="font-semibold text-sky-300">Left Only ({diff.left_only.length})</div>
                  {diff.left_only.map((m: any) => (
                    <div key={m.id} className="p-2 rounded bg-slate-900">[{m.role}] {m.content.slice(0, 180)}</div>
                  ))}
                </div>
                <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 space-y-1.5">
                  <div className="font-semibold text-amber-300">Right Only ({diff.right_only.length})</div>
                  {diff.right_only.map((m: any) => (
                    <div key={m.id} className="p-2 rounded bg-slate-900">[{m.role}] {m.content.slice(0, 180)}</div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
