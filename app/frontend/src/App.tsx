import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  BookMarked,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  Download,
  Eye,
  GitBranch,
  History,
  Image as ImageIcon,
  Languages,
  LogOut,
  Menu,
  MessageSquare,
  Mic,
  Moon,
  Pin,
  Plus,
  RefreshCw,
  Search,
  Send,
  Share2,
  Shield,
  Sliders,
  Square,
  Sun,
  Swords,
  Trash2,
  WifiOff,
  Wrench,
  Zap,
} from "lucide-react";
import { AdminPanel } from "./components/AdminPanel";
import { ArenaView } from "./components/ArenaView";
import { AuthScreen } from "./components/AuthScreen";
import { ExtrasView } from "./components/ExtrasView";
import { GitTreeModal } from "./components/GitTreeModal";
import { KnowledgeView } from "./components/KnowledgeView";
import { MarkdownRenderer } from "./components/MarkdownRenderer";
import { ReplayModal } from "./components/ReplayModal";
import { apiFetch, getCookie, streamSSE } from "./lib/api";
import { Lang, TRANSLATIONS } from "./lib/i18n";

export function App() {
  const [user, setUser] = useState<any>(null);
  const [mustChangeUser, setMustChangeUser] = useState<any>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [lang, setLang] = useState<Lang>("fa");
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [view, setView] = useState<"chat" | "arena" | "rag" | "extras" | "admin">("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const [conversations, setConversations] = useState<any[]>([]);
  const [activeConvId, setActiveConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<any[]>([]);
  const [searchQ, setSearchQ] = useState("");

  const [models, setModels] = useState<any[]>([]);
  const [personas, setPersonas] = useState<any[]>([]);
  const [quota, setQuota] = useState<any>(null);
  const [estCost, setEstCost] = useState<number>(1);

  // Composer state
  const [prompt, setPrompt] = useState("");
  const [images, setImages] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [routerEnabled, setRouterEnabled] = useState(true);
  const [useRag, setUseRag] = useState(true);
  const [useTools, setUseTools] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [streamId, setStreamId] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Creative drawers & modals
  const [showBudget, setShowBudget] = useState(false);
  const [budgetData, setBudgetData] = useState<any>(null);
  const [excludedHistIds, setExcludedHistIds] = useState<number[]>([]);
  const [excludedChunkIds, setExcludedChunkIds] = useState<number[]>([]);
  const [evidenceLensMsgId, setEvidenceLensMsgId] = useState<number | null>(null);
  const [timelineMsgId, setTimelineMsgId] = useState<number | null>(null);
  const [showGitModal, setShowGitModal] = useState(false);
  const [showReplayModal, setShowReplayModal] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [voiceInfo, setVoiceInfo] = useState<string>("");
  const [statusBanner, setStatusBanner] = useState<string>("");

  const t = TRANSLATIONS[lang];

  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "fa" ? "rtl" : "ltr";
  }, [lang]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  const loadWorkspaceData = async () => {
    const [convs, mods, pers, q] = await Promise.all([
      apiFetch<any[]>("/api/conversations"),
      apiFetch<any[]>("/api/models"),
      apiFetch<any[]>("/api/personas"),
      apiFetch<any>("/api/quota/me"),
    ]);
    setConversations(convs);
    setModels(mods);
    setPersonas(pers);
    setQuota(q);
  };

  useEffect(() => {
    apiFetch<any>("/api/auth/me")
      .then((res) => {
        if (res.user?.must_change_password) {
          setMustChangeUser(res.user);
        } else {
          setUser(res.user);
          if (res.user?.preferred_language) setLang(res.user.preferred_language);
          if (res.user?.theme) setTheme(res.user.theme);
          loadWorkspaceData().catch(() => {});
        }
      })
      .catch(() => {})
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    if (!user) return;
    const timer = setTimeout(() => {
      apiFetch<any>("/api/quota/estimate", {
        method: "POST",
        body: JSON.stringify({
          prompt,
          has_images: images.length > 0,
          use_tools: useTools,
          use_rag: useRag,
          model_name: selectedModel,
        }),
      })
        .then((d) => setEstCost(d.estimated_credits))
        .catch(() => {});
    }, 200);
    return () => clearTimeout(timer);
  }, [prompt, images, useTools, useRag, selectedModel, user]);

  const openConversation = async (id: number) => {
    setActiveConvId(id);
    setView("chat");
    setSidebarOpen(false);
    const data = await apiFetch<any>(`/api/conversations/${id}`);
    setMessages(data.messages || []);
    setExcludedHistIds([]);
    setExcludedChunkIds([]);
  };

  const refreshActiveConv = async () => {
    if (activeConvId) await openConversation(activeConvId);
    const convs = await apiFetch<any[]>("/api/conversations");
    setConversations(convs);
  };

  const handleToggleLang = async () => {
    const next: Lang = lang === "fa" ? "en" : "fa";
    setLang(next);
    if (user) {
      apiFetch("/api/auth/preferences", {
        method: "PATCH",
        body: JSON.stringify({ preferred_language: next }),
      }).catch(() => {});
    }
  };

  const handleToggleTheme = async () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    if (user) {
      apiFetch("/api/auth/preferences", {
        method: "PATCH",
        body: JSON.stringify({ theme: next }),
      }).catch(() => {});
    }
  };

  const refreshBudget = async () => {
    const d = await apiFetch("/api/chat/context-budget", {
      method: "POST",
      body: JSON.stringify({
        conversation_id: activeConvId,
        prompt,
        use_rag: useRag,
        excluded_chunk_ids: excludedChunkIds,
        excluded_history_ids: excludedHistIds,
      }),
    });
    setBudgetData(d);
  };

  const handleSend = async () => {
    if (!prompt.trim() || streaming) return;
    const textToSend = prompt.trim();
    const imgsToSend = [...images];
    setPrompt("");
    setImages([]);
    setStreaming(true);
    setStatusBanner("");

    const tempUserId = Date.now();
    const tempAsstId = tempUserId + 1;
    setMessages((prev) => [
      ...prev,
      { id: tempUserId, role: "user", content: textToSend },
      { id: tempAsstId, role: "assistant", content: "", thinking_content: "", timeline: [], citations: [] },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      let resolvedConvId = activeConvId;
      await streamSSE(
        "/api/chat/stream",
        {
          conversation_id: activeConvId,
          prompt: textToSend,
          images: imgsToSend,
          model_override: selectedModel || null,
          use_rag: useRag,
          use_tools: useTools,
          router_enabled: routerEnabled,
          excluded_chunk_ids: excludedChunkIds,
          excluded_history_ids: excludedHistIds,
        },
        (ev, data) => {
          if (ev === "meta") {
            setStreamId(data.stream_id);
            if (!resolvedConvId && data.conversation_id) {
              resolvedConvId = data.conversation_id;
              setActiveConvId(data.conversation_id);
            }
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAsstId
                  ? { ...m, router_meta: data.router, citations: data.rag_chunks || [] }
                  : m
              )
            );
          } else if (ev === "step") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAsstId ? { ...m, timeline: [...(m.timeline || []), data] } : m
              )
            );
          } else if (ev === "thinking") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAsstId
                  ? { ...m, thinking_content: (m.thinking_content || "") + (data.text || "") }
                  : m
              )
            );
          } else if (ev === "content") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAsstId ? { ...m, content: (m.content || "") + (data.text || "") } : m
              )
            );
          } else if (ev === "evidence") {
            setMessages((prev) =>
              prev.map((m) => (m.id === tempAsstId ? { ...m, evidence: data } : m))
            );
          } else if (ev === "error") {
            setStatusBanner(data.message || "Error");
          }
        },
        controller.signal
      );

      if (resolvedConvId) {
        const convData = await apiFetch<any>(`/api/conversations/${resolvedConvId}`);
        setMessages(convData.messages || []);
      }
      await loadWorkspaceData();
    } catch (err: any) {
      if (err?.name !== "AbortError") {
        setStatusBanner(err?.message || "Stream failed");
      }
    } finally {
      setStreaming(false);
      setStreamId(null);
      abortRef.current = null;
    }
  };

  const handleStop = async () => {
    if (streamId) {
      apiFetch(`/api/chat/cancel/${streamId}`, { method: "POST" }).catch(() => {});
    }
    abortRef.current?.abort();
  };

  const handleAttachImage = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || "");
      const b64 = res.includes(",") ? res.split(",")[1] : res;
      setImages((prev) => [...prev, b64]);
    };
    reader.readAsDataURL(file);
  };

  const handleVoiceCheck = async () => {
    const st = await apiFetch<any>("/api/voice/status");
    setVoiceInfo(st.message);
  };

  if (!authChecked) {
    return (
      <div className="h-screen flex items-center justify-center bg-slate-950 text-slate-300 text-sm">
        HamtaChat...
      </div>
    );
  }

  if (!user) {
    return (
      <AuthScreen
        lang={lang}
        onToggleLang={handleToggleLang}
        mustChangeUser={mustChangeUser}
        onSuccess={(u) => {
          if (u.must_change_password) {
            setMustChangeUser(u);
          } else {
            setMustChangeUser(null);
            setUser(u);
            loadWorkspaceData().catch(() => {});
          }
        }}
      />
    );
  }

  const isDark = theme === "dark";

  return (
    <div
      className={`h-screen flex overflow-hidden ${
        isDark ? "bg-slate-950 text-slate-100" : "bg-slate-50 text-slate-900"
      }`}
    >
      {/* Sidebar */}
      <aside
        className={`${
          sidebarOpen ? "fixed inset-y-0 z-40 flex" : "hidden md:flex"
        } w-72 flex-col border-e ${
          isDark ? "bg-slate-900 border-slate-800" : "bg-white border-slate-200"
        }`}
      >
        <div className="p-4 border-b border-slate-800/60 flex items-center justify-between">
          <div>
            <div className="font-bold text-indigo-400 text-lg">{t.appName}</div>
            <div className="text-[11px] text-slate-400 flex items-center gap-1">
              <WifiOff className="w-3 h-3 text-emerald-400" /> {t.offlineReady}
            </div>
          </div>
          <button
            onClick={() => {
              setActiveConvId(null);
              setMessages([]);
              setView("chat");
              setSidebarOpen(false);
            }}
            className="px-2.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs flex items-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" /> {t.newChat}
          </button>
        </div>

        {/* Quota Economy Energy Bar */}
        {quota && (
          <div className="p-3 mx-3 mt-3 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5 text-[11px]">
            <div className="flex items-center justify-between text-slate-300">
              <span className="flex items-center gap-1 font-medium text-amber-300">
                <Zap className="w-3.5 h-3.5" /> {t.energyBar}
              </span>
              <span>{quota.timezone}</span>
            </div>
            <div className="flex justify-between text-slate-400">
              <span>
                {t.messagesLeft}:{" "}
                <b className="text-slate-200">
                  {quota.messages_remaining < 0 ? t.unlimited : quota.messages_remaining}
                </b>
              </span>
              <span>
                {t.creditsLeft}:{" "}
                <b className="text-emerald-300">
                  {quota.credits_remaining < 0 ? t.unlimited : quota.credits_remaining}
                </b>
              </span>
            </div>
          </div>
        )}

        {/* Search */}
        <div className="p-3">
          <div className="flex items-center gap-2 rounded-xl bg-slate-950/50 border border-slate-800 px-2.5 py-1.5">
            <Search className="w-3.5 h-3.5 text-slate-400" />
            <input
              value={searchQ}
              onChange={async (e) => {
                const v = e.target.value;
                setSearchQ(v);
                if (!v.trim()) {
                  apiFetch<any[]>("/api/conversations").then(setConversations).catch(() => {});
                } else {
                  apiFetch<any[]>(`/api/conversations/search?q=${encodeURIComponent(v)}`)
                    .then(setConversations)
                    .catch(() => {});
                }
              }}
              placeholder={t.searchChats}
              className="w-full bg-transparent text-xs focus:outline-none"
            />
          </div>
        </div>

        {/* Conversations list */}
        <div className="flex-1 overflow-y-auto px-2 space-y-1">
          {conversations.map((c) => (
            <div
              key={c.id}
              onClick={() => openConversation(c.id)}
              className={`group p-2.5 rounded-xl cursor-pointer text-xs flex items-center justify-between gap-2 ${
                activeConvId === c.id
                  ? "bg-indigo-600/20 border border-indigo-500/40 text-indigo-200"
                  : "hover:bg-slate-800/50 text-slate-300"
              }`}
            >
              <span className="truncate flex items-center gap-1.5">
                {c.is_pinned && <Pin className="w-3 h-3 text-amber-400 shrink-0" />}
                {c.title}
              </span>
              <div className="hidden group-hover:flex items-center gap-1 shrink-0">
                <button
                  onClick={async (e) => {
                    e.stopPropagation();
                    await apiFetch(`/api/conversations/${c.id}`, {
                      method: "PATCH",
                      body: JSON.stringify({ is_pinned: !c.is_pinned }),
                    });
                    refreshActiveConv();
                  }}
                  className="p-1 hover:text-amber-300"
                >
                  <Pin className="w-3 h-3" />
                </button>
                <button
                  onClick={async (e) => {
                    e.stopPropagation();
                    await apiFetch(`/api/conversations/${c.id}`, { method: "DELETE" });
                    if (activeConvId === c.id) {
                      setActiveConvId(null);
                      setMessages([]);
                    }
                    refreshActiveConv();
                  }}
                  className="p-1 hover:text-rose-400"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            </div>
          ))}
        </div>

        {/* User Footer */}
        <div className="p-3 border-t border-slate-800/60 flex items-center justify-between text-xs">
          <div className="truncate">
            <div className="font-semibold">{user.username}</div>
            <div className="text-[11px] text-slate-400">{user.role?.display_name}</div>
          </div>
          <div className="flex items-center gap-1">
            <button onClick={handleToggleTheme} className="p-1.5 rounded-lg hover:bg-slate-800" title="Theme">
              {isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <button onClick={handleToggleLang} className="p-1.5 rounded-lg hover:bg-slate-800" title="FA/EN">
              <Languages className="w-4 h-4" />
            </button>
            <button
              onClick={async () => {
                await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
                setUser(null);
              }}
              className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-400"
              title={t.logout}
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Navbar */}
        <header
          className={`h-14 border-b px-3 md:px-5 flex items-center justify-between gap-2 shrink-0 ${
            isDark ? "bg-slate-900/70 border-slate-800" : "bg-white border-slate-200"
          }`}
        >
          <div className="flex items-center gap-1.5 overflow-x-auto">
            <button onClick={() => setSidebarOpen(!sidebarOpen)} className="md:hidden p-2 rounded-lg hover:bg-slate-800">
              <Menu className="w-5 h-5" />
            </button>
            {[
              { id: "chat", label: t.chatTab, icon: MessageSquare },
              { id: "arena", label: t.arenaTab, icon: Swords },
              { id: "rag", label: t.ragTab, icon: Database },
              { id: "extras", label: t.extrasTab, icon: BookMarked },
              ...(user.role?.is_admin ? [{ id: "admin", label: t.adminTab, icon: Shield }] : []),
            ].map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  onClick={() => setView(item.id as any)}
                  className={`px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap flex items-center gap-1.5 transition ${
                    view === item.id
                      ? "bg-indigo-600 text-white"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/60"
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" /> {item.label}
                </button>
              );
            })}
          </div>

          {view === "chat" && activeConvId && (
            <div className="flex items-center gap-1.5 shrink-0 text-xs">
              <button
                onClick={() => setShowGitModal(true)}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 flex items-center gap-1"
                title={t.convGit}
              >
                <GitBranch className="w-3.5 h-3.5 text-indigo-400" />
                <span className="hidden lg:inline">{t.convGit}</span>
              </button>
              <button
                onClick={() => setShowReplayModal(true)}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 flex items-center gap-1"
                title={t.timeTravel}
              >
                <History className="w-3.5 h-3.5 text-amber-400" />
                <span className="hidden lg:inline">{t.timeTravel}</span>
              </button>
              <a
                href={`/api/conversations/${activeConvId}/export?format=md`}
                className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700"
                title={t.exportMd}
              >
                <Download className="w-3.5 h-3.5" />
              </a>
              <button
                onClick={async () => {
                  const res = await apiFetch(`/api/conversations/${activeConvId}/share`, { method: "POST" });
                  setStatusBanner(`Share link: ${window.location.origin}/api/share/${res.share_token}`);
                }}
                className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700"
                title={t.shareLink}
              >
                <Share2 className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </header>

        {/* Active View Body */}
        <main className="flex-1 overflow-y-auto">
          {view === "arena" && <ArenaView models={models} lang={lang} />}
          {view === "rag" && (
            <KnowledgeView lang={lang} canUpload={Boolean(user.role?.can_upload_rag || user.role?.is_admin)} />
          )}
          {view === "extras" && (
            <ExtrasView
              lang={lang}
              onUsePrompt={(txt) => {
                setPrompt(txt);
                setView("chat");
              }}
            />
          )}
          {view === "admin" && user.role?.is_admin && <AdminPanel lang={lang} />}

          {view === "chat" && (
            <div className="h-full flex flex-col max-w-4xl mx-auto px-3 md:px-6">
              {statusBanner && (
                <div className="mt-3 p-2.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-xs text-indigo-200 flex justify-between">
                  <span>{statusBanner}</span>
                  <button onClick={() => setStatusBanner("")}>✕</button>
                </div>
              )}

              {/* Messages */}
              <div className="flex-1 py-4 space-y-4">
                {messages.length === 0 && (
                  <div className="py-16 text-center space-y-3">
                    <div className="text-2xl font-bold text-indigo-400">{t.appName}</div>
                    <p className="text-sm text-slate-400 max-w-md mx-auto">{t.subtitle}</p>
                    <div className="flex flex-wrap justify-center gap-2 pt-2 text-xs text-slate-400">
                      <span className="px-3 py-1 rounded-full bg-slate-900 border border-slate-800">Ollama / vLLM</span>
                      <span className="px-3 py-1 rounded-full bg-slate-900 border border-slate-800">Conversation Git</span>
                      <span className="px-3 py-1 rounded-full bg-slate-900 border border-slate-800">Evidence Lens</span>
                      <span className="px-3 py-1 rounded-full bg-slate-900 border border-slate-800">Hybrid RAG</span>
                    </div>
                  </div>
                )}

                {messages.map((m) => (
                  <div
                    key={m.id}
                    className={`rounded-2xl p-4 border ${
                      m.role === "user"
                        ? "bg-indigo-600/15 border-indigo-500/30 ms-6 md:ms-16"
                        : isDark
                        ? "bg-slate-900/90 border-slate-800 me-4 md:me-12"
                        : "bg-white border-slate-200 me-4 md:me-12"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-2 text-[11px] text-slate-400">
                      <div className="flex items-center gap-2">
                        <span className="font-bold text-indigo-300 uppercase">{m.role}</span>
                        {m.model_used && <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">{m.model_used}</span>}
                        {m.router_meta && (
                          <span className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                            {t.routerBadge}: {m.router_meta.category}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        {m.role === "assistant" && m.evidence && (
                          <button
                            onClick={() => setEvidenceLensMsgId(evidenceLensMsgId === m.id ? null : m.id)}
                            className="px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 flex items-center gap-1"
                          >
                            <Eye className="w-3 h-3" /> {t.evidenceLens} ({Math.round((m.evidence.overall_confidence || 0) * 100)}%)
                          </button>
                        )}
                        {m.role === "assistant" && (m.timeline?.length > 0 || m.citations?.length > 0) && (
                          <button
                            onClick={() => setTimelineMsgId(timelineMsgId === m.id ? null : m.id)}
                            className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 flex items-center gap-1"
                          >
                            <Activity className="w-3 h-3" /> {t.timeline}
                          </button>
                        )}
                        <button
                          onClick={() => {
                            navigator.clipboard?.writeText(m.content || "");
                            setCopiedId(m.id);
                            setTimeout(() => setCopiedId(null), 1200);
                          }}
                          className="p-1 hover:text-white"
                          title={t.copy}
                        >
                          {copiedId === m.id ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                        </button>
                      </div>
                    </div>

                    {m.thinking_content && (
                      <details className="mb-3 rounded-xl bg-slate-950/70 border border-slate-800 p-2.5 text-xs text-slate-400">
                        <summary className="cursor-pointer font-medium text-indigo-300">{t.thinkingLabel}</summary>
                        <div className="mt-2 whitespace-pre-wrap">{m.thinking_content}</div>
                      </details>
                    )}

                    <MarkdownRenderer content={m.content || ""} />

                    {/* Feature #4: Confidence & Evidence Lens Drawer */}
                    {evidenceLensMsgId === m.id && m.evidence?.claims && (
                      <div className="mt-3 p-3 rounded-xl bg-slate-950 border border-sky-500/30 space-y-2 text-xs">
                        <div className="font-bold text-sky-300">{t.evidenceLens}</div>
                        {m.evidence.claims.map((cl: any, idx: number) => (
                          <div key={idx} className="p-2 rounded-lg bg-slate-900 border border-slate-800 space-y-1">
                            <div className="flex justify-between items-center gap-2">
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                                  cl.status === "supported"
                                    ? "bg-emerald-500/20 text-emerald-300"
                                    : cl.status === "partial"
                                    ? "bg-amber-500/20 text-amber-300"
                                    : "bg-rose-500/20 text-rose-300"
                                }`}
                              >
                                {cl.status === "supported"
                                  ? t.supported
                                  : cl.status === "partial"
                                  ? t.partial
                                  : t.ungrounded}
                              </span>
                              <span className="text-slate-400">{Math.round((cl.confidence || 0) * 100)}%</span>
                            </div>
                            <p className="text-slate-200">{cl.claim}</p>
                            {cl.citation && (
                              <div className="text-[11px] text-indigo-300 bg-indigo-950/40 p-1.5 rounded">
                                📄 {cl.citation.filename}: “{cl.citation.excerpt}”
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Feature #5: Interactive Thinking Timeline Drawer */}
                    {timelineMsgId === m.id && (
                      <div className="mt-3 p-3 rounded-xl bg-slate-950 border border-amber-500/30 space-y-2 text-xs">
                        <div className="font-bold text-amber-300">{t.timeline}</div>
                        {m.timeline?.map((st: any, idx: number) => (
                          <div key={idx} className="p-2 rounded bg-slate-900 border border-slate-800">
                            <span className="font-mono text-indigo-300">[{st.step}]</span> {st.title || JSON.stringify(st)}
                          </div>
                        ))}
                        {m.citations?.length > 0 && activeConvId && (
                          <div className="space-y-1.5 pt-2 border-t border-slate-800">
                            <div className="text-slate-400">
                              {lang === "fa"
                                ? "مداخله در تایم‌لاین: منابع نامرتبط را حذف و بازتولید کنید:"
                                : "Intervene: exclude a chunk and regenerate:"}
                            </div>
                            {m.citations.map((cit: any) => (
                              <label key={cit.chunk_id} className="flex items-center gap-2 text-[11px]">
                                <input
                                  type="checkbox"
                                  checked={!excludedChunkIds.includes(cit.chunk_id)}
                                  onChange={() =>
                                    setExcludedChunkIds((prev) =>
                                      prev.includes(cit.chunk_id)
                                        ? prev.filter((x) => x !== cit.chunk_id)
                                        : [...prev, cit.chunk_id]
                                    )
                                  }
                                />
                                <span>{cit.filename} (#{cit.chunk_id})</span>
                              </label>
                            ))}
                            <button
                              onClick={async () => {
                                await apiFetch("/api/chat/regenerate-with-overrides", {
                                  method: "POST",
                                  body: JSON.stringify({
                                    conversation_id: activeConvId,
                                    assistant_message_id: m.id,
                                    excluded_chunk_ids: excludedChunkIds,
                                  }),
                                });
                                await refreshActiveConv();
                              }}
                              className="px-3 py-1 rounded-lg bg-amber-600 text-white flex items-center gap-1"
                            >
                              <RefreshCw className="w-3 h-3" /> {t.regenerate}
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {/* Feature #6: Context Budget Visualizer */}
              <div className="pb-2">
                <button
                  onClick={() => {
                    const next = !showBudget;
                    setShowBudget(next);
                    if (next) refreshBudget().catch(() => {});
                  }}
                  className="text-[11px] text-slate-400 hover:text-indigo-300 flex items-center gap-1 mb-1.5"
                >
                  <Sliders className="w-3 h-3" /> {t.contextBudget}
                  {showBudget ? <ChevronDown className="w-3 h-3" /> : <ChevronUp className="w-3 h-3" />}
                </button>
                {showBudget && budgetData && (
                  <div className="mb-2 p-3 rounded-xl bg-slate-900 border border-slate-800 text-xs space-y-2">
                    <div className="flex justify-between">
                      <span>
                        Used: <b>{budgetData.used_tokens}</b> / {budgetData.available_input_budget} tokens ({budgetData.utilization_pct}%)
                      </span>
                      <button
                        onClick={async () => {
                          const res = await apiFetch("/api/chat/compress-history", {
                            method: "POST",
                            body: JSON.stringify({ conversation_id: activeConvId, prompt }),
                          });
                          setStatusBanner(`Compressed older history (saved ~${res.saved_tokens} tokens).`);
                        }}
                        className="px-2 py-0.5 rounded bg-indigo-600/20 text-indigo-300"
                      >
                        {t.compressHistory}
                      </button>
                    </div>
                    <div className="h-2 rounded-full bg-slate-950 overflow-hidden flex">
                      <div style={{ width: "15%" }} className="bg-indigo-500" title="System" />
                      <div style={{ width: "25%" }} className="bg-emerald-500" title="RAG" />
                      <div style={{ width: `${Math.min(60, budgetData.utilization_pct)}%` }} className="bg-amber-500" title="History" />
                    </div>
                  </div>
                )}

                {/* Composer */}
                <div
                  className={`rounded-2xl border p-3 space-y-2.5 ${
                    isDark ? "bg-slate-900 border-slate-800" : "bg-white border-slate-300"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <select
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="rounded-lg bg-slate-950/60 border border-slate-700 px-2 py-1 text-slate-200"
                    >
                      <option value="">{routerEnabled ? "Auto (Adaptive Router)" : "Default Model"}</option>
                      {models.map((m) => (
                        <option key={`${m.provider_name}-${m.model}`} value={m.model}>
                          {m.model} ({m.provider_name})
                        </option>
                      ))}
                    </select>
                    <label className="flex items-center gap-1 cursor-pointer text-slate-300">
                      <input type="checkbox" checked={routerEnabled} onChange={(e) => setRouterEnabled(e.target.checked)} />
                      {t.routerBadge}
                    </label>
                    <label className="flex items-center gap-1 cursor-pointer text-slate-300">
                      <input type="checkbox" checked={useRag} onChange={(e) => setUseRag(e.target.checked)} />
                      {t.useRag}
                    </label>
                    <label className="flex items-center gap-1 cursor-pointer text-slate-300">
                      <input type="checkbox" checked={useTools} onChange={(e) => setUseTools(e.target.checked)} />
                      <Wrench className="w-3 h-3" /> {t.useTools}
                    </label>
                    <span className="ms-auto text-amber-300">
                      {t.estimatedCost}: ~{estCost} ⚡
                    </span>
                  </div>

                  {images.length > 0 && (
                    <div className="flex gap-2">
                      {images.map((_, i) => (
                        <span key={i} className="px-2 py-1 rounded bg-indigo-500/20 text-indigo-300 text-[11px]">
                          🖼 Image #{i + 1}
                        </span>
                      ))}
                    </div>
                  )}

                  {voiceInfo && <div className="text-[11px] text-slate-400">{voiceInfo}</div>}

                  <div className="flex items-end gap-2">
                    <label className="p-2 rounded-xl bg-slate-800/80 hover:bg-slate-700 cursor-pointer" title={t.attachImage}>
                      <ImageIcon className="w-4 h-4 text-slate-300" />
                      <input type="file" accept="image/*" className="hidden" onChange={handleAttachImage} />
                    </label>
                    <button
                      type="button"
                      onClick={handleVoiceCheck}
                      className="p-2 rounded-xl bg-slate-800/80 hover:bg-slate-700"
                      title={t.voiceInput}
                    >
                      <Mic className="w-4 h-4 text-slate-300" />
                    </button>
                    <textarea
                      rows={2}
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          handleSend();
                        }
                      }}
                      placeholder={t.placeholder}
                      className="flex-1 bg-transparent resize-none text-sm focus:outline-none py-1"
                    />
                    {streaming ? (
                      <button
                        onClick={handleStop}
                        className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-medium flex items-center gap-1.5"
                      >
                        <Square className="w-3.5 h-3.5" /> {t.stop}
                      </button>
                    ) : (
                      <button
                        onClick={handleSend}
                        disabled={!prompt.trim()}
                        className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium flex items-center gap-1.5 disabled:opacity-40"
                      >
                        <Send className="w-3.5 h-3.5" /> {t.send}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      {showGitModal && activeConvId && (
        <GitTreeModal
          conversationId={activeConvId}
          lang={lang}
          onClose={() => setShowGitModal(false)}
          onBranchChanged={refreshActiveConv}
        />
      )}
      {showReplayModal && activeConvId && (
        <ReplayModal
          conversationId={activeConvId}
          models={models}
          lang={lang}
          onClose={() => setShowReplayModal(false)}
        />
      )}
    </div>
  );
}

export default App;
