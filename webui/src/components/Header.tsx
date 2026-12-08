import { BarChart3, Bot, CalendarClock, Lightbulb, Lock, LogOut, Moon, Search, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Me } from "../lib/api";
import { useLocation } from "../lib/router";
import { cn } from "../lib/utils";
import { Logo } from "./Logo";
import { ThemeToggle, toggleTheme } from "./ThemeToggle";
import { Link } from "./ui/link";

export function Header({ me, onLogout, children, bare }: { me: Me; onLogout: () => void; children?: React.ReactNode; bare?: boolean }) {
  const [ai, setAi] = useState(me.ai);
  const toggleAi = async () => {
    const r = await api.aiSettings(!ai.enabled);
    setAi(r.ai);
    window.dispatchEvent(new CustomEvent("studi:ai", { detail: r.ai }));
  };
  const { path } = useLocation();
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!menu.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const nav = [
    { to: "/", label: "Suche", icon: Search, active: path === "/" },
    { to: "/fuer-dich", label: "Für dich", icon: CalendarClock, active: path === "/fuer-dich" },
    { to: "/quellen", label: "Quellen", icon: RefreshCw, active: path === "/quellen" },
    { to: "/assistenten", label: "KI-Assistenten", icon: Bot, active: path === "/assistenten" },
    { to: "/wuensche", label: "Feedback & Wünsche", icon: Lightbulb, active: path === "/wuensche" },
    ...(me.admin ? [{ to: "/admin", label: "Dashboard", icon: BarChart3, active: path === "/admin" }] : []),
  ];
  return (
    <header className={cn("sticky top-0 z-30", bare ? "" : "border-b border-zinc-200/70 bg-white/85 backdrop-blur-xl dark:border-zinc-800/70 dark:bg-zinc-950/80")}>
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:gap-5 sm:px-6">
        {!bare && <Link to="/" aria-label="Startseite" className="shrink-0"><Logo size="sm" /></Link>}
        <div className="min-w-0 flex-1">{children}</div>
        <nav className="hidden items-center gap-1 sm:flex">
          {nav.map((n) => (
            <Link key={n.to} to={n.to}
              className={cn("rounded-lg px-3 py-1.5 text-sm font-medium transition-colors",
                n.active ? "bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-white" : "text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white")}>
              {n.label}
            </Link>
          ))}
        </nav>
        <ThemeToggle className={bare ? "" : "hidden sm:inline-flex"} />
        <div className="relative shrink-0" ref={menu}>
          <button onClick={() => setOpen(!open)} aria-label="Konto"
            className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-full bg-gradient-to-br from-accent-500 to-violet-500 text-sm font-semibold uppercase text-white ring-2 ring-white dark:ring-zinc-950">
            {(me.name || me.email)[0]}
          </button>
          {open && (
            <div className="absolute right-0 mt-2 w-64 animate-fade-in rounded-2xl border border-zinc-200 bg-white p-1.5 shadow-xl dark:border-zinc-800 dark:bg-zinc-900">
              <div className="px-3 py-2.5">
                <div className="truncate text-sm font-medium capitalize">{me.name}</div>
                <div className="truncate text-xs text-zinc-500">{me.email}</div>
              </div>
              <div className="my-1 h-px bg-zinc-100 dark:bg-zinc-800" />
              {nav.map((n) => (
                <Link key={n.to} to={n.to} onClickCapture={() => setOpen(false)}
                  className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-700 hover:bg-zinc-50 sm:hidden dark:text-zinc-300 dark:hover:bg-zinc-800">
                  <n.icon className="h-4 w-4" /> {n.label}
                </Link>
              ))}
              {ai.available && (
                <button onClick={toggleAi}
                  className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-700 hover:bg-zinc-50 dark:text-zinc-300 dark:hover:bg-zinc-800">
                  <Sparkles className="h-4 w-4" /> KI-Antworten
                  <span className={cn("ml-auto rounded-full px-2 py-0.5 text-[11px] font-semibold", ai.enabled ? "bg-accent-100 text-accent-700 dark:bg-accent-500/20 dark:text-accent-300" : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800")}>{ai.enabled ? "an" : "aus"}</span>
                </button>
              )}
              {ai.available && ai.enabled && (
                <button onClick={async () => { const r = await api.aiPersonal(!ai.personal); setAi(r.ai); window.dispatchEvent(new CustomEvent("studi:ai", { detail: r.ai })); }}
                  className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-700 hover:bg-zinc-50 dark:text-zinc-300 dark:hover:bg-zinc-800">
                  <Lock className="h-4 w-4" /> KI nutzt Mail & Telegram
                  <span className={cn("ml-auto rounded-full px-2 py-0.5 text-[11px] font-semibold", ai.personal ? "bg-accent-100 text-accent-700 dark:bg-accent-500/20 dark:text-accent-300" : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800")}>{ai.personal ? "an" : "aus"}</span>
                </button>
              )}
              <button onClick={() => { toggleTheme(); setOpen(false); }}
                className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-700 hover:bg-zinc-50 sm:hidden dark:text-zinc-300 dark:hover:bg-zinc-800">
                <Moon className="h-4 w-4" /> Hell / Dunkel
              </button>
              <button onClick={onLogout}
                className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-zinc-700 hover:bg-zinc-50 dark:text-zinc-300 dark:hover:bg-zinc-800">
                <LogOut className="h-4 w-4" /> Abmelden
              </button>
            </div>
          )}
        </div>
      </div>
      {!bare && (
        <nav className="flex gap-1 overflow-x-auto px-3 pb-2 sm:hidden" aria-label="Bereiche">
          {nav.map((n) => (
            <Link key={n.to} to={n.to}
              className={cn("flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-[13px] font-medium transition-colors",
                n.active ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900" : "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300")}>
              <n.icon className="h-3.5 w-3.5" /> {n.label}
            </Link>
          ))}
        </nav>
      )}
    </header>
  );
}
