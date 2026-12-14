import React, { useEffect, useState } from "react";
import { KeyRound, Languages, Lock, ShieldCheck, UserPlus, WifiOff } from "lucide-react";
import { apiFetch } from "../lib/api";
import { Lang, TRANSLATIONS } from "../lib/i18n";

interface AuthScreenProps {
  lang: Lang;
  onToggleLang: () => void;
  onSuccess: (user: any) => void;
  mustChangeUser?: any | null;
}

export const AuthScreen: React.FC<AuthScreenProps> = ({
  lang,
  onToggleLang,
  onSuccess,
  mustChangeUser,
}) => {
  const t = TRANSLATIONS[lang];
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [email, setEmail] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [regMode, setRegMode] = useState<string>("open");

  const [currPass, setCurrPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    apiFetch<{ registration_mode: string }>("/api/auth/public-config")
      .then((d) => setRegMode(d.registration_mode || "open"))
      .catch(() => {});
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (mustChangeUser) {
        const res = await apiFetch("/api/auth/change-password", {
          method: "POST",
          body: JSON.stringify({ current_password: currPass, new_password: newPass }),
        });
        onSuccess(res.user);
        return;
      }
      if (mode === "login") {
        const res = await apiFetch("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ username, password }),
        });
        onSuccess(res.user);
      } else {
        const res = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            username,
            password,
            email: email || undefined,
            invite_code: inviteCode || undefined,
          }),
        });
        onSuccess(res.user);
      }
    } catch (err: any) {
      setError(err?.message || "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-100 p-4">
      <div className="w-full max-w-md rounded-2xl bg-slate-900/90 border border-slate-800 shadow-2xl p-6 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-indigo-400">{t.appName}</h1>
            <p className="text-xs text-slate-400 mt-1">{t.subtitle}</p>
          </div>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-1 text-[11px] text-emerald-300">
              <WifiOff className="w-3 h-3" /> {t.offlineReady}
            </span>
            <button
              type="button"
              onClick={onToggleLang}
              className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
              title="FA / EN"
            >
              <Languages className="w-4 h-4" />
            </button>
          </div>
        </div>

        {mustChangeUser ? (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 shrink-0" />
              <span>{t.mustChangePassword}</span>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">{t.currentPassword}</label>
              <input
                type="password"
                required
                value={currPass}
                onChange={(e) => setCurrPass(e.target.value)}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">{t.newPassword}</label>
              <input
                type="password"
                required
                minLength={8}
                value={newPass}
                onChange={(e) => setNewPass(e.target.value)}
                className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
              />
            </div>
            {error && <p className="text-xs text-rose-400">{error}</p>}
            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-xl bg-indigo-600 hover:bg-indigo-500 py-2.5 text-sm font-medium transition disabled:opacity-50"
            >
              {t.savePassword}
            </button>
          </form>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 p-1 rounded-xl bg-slate-950 border border-slate-800">
              <button
                type="button"
                onClick={() => setMode("login")}
                className={`py-2 rounded-lg text-xs font-medium flex items-center justify-center gap-1.5 ${
                  mode === "login" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                <KeyRound className="w-3.5 h-3.5" /> {t.login}
              </button>
              <button
                type="button"
                disabled={regMode === "closed"}
                onClick={() => setMode("register")}
                className={`py-2 rounded-lg text-xs font-medium flex items-center justify-center gap-1.5 disabled:opacity-40 ${
                  mode === "register" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                <UserPlus className="w-3.5 h-3.5" /> {t.register}
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-3.5">
              <div>
                <label className="block text-xs text-slate-400 mb-1">{t.username}</label>
                <input
                  type="text"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">{t.password}</label>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
                />
              </div>
              {mode === "register" && (
                <>
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">{t.email}</label>
                    <input
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
                    />
                  </div>
                  {regMode === "invite_only" && (
                    <div>
                      <label className="block text-xs text-slate-400 mb-1">{t.inviteCode}</label>
                      <input
                        type="text"
                        required
                        value={inviteCode}
                        onChange={(e) => setInviteCode(e.target.value)}
                        className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
                      />
                    </div>
                  )}
                </>
              )}
              {error && <p className="text-xs text-rose-400">{error}</p>}
              <button
                type="submit"
                disabled={loading}
                className="w-full rounded-xl bg-indigo-600 hover:bg-indigo-500 py-2.5 text-sm font-medium flex items-center justify-center gap-2 transition disabled:opacity-50"
              >
                <Lock className="w-4 h-4" />
                {mode === "login" ? t.login : t.register}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
};
