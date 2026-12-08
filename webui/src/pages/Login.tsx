import { ArrowRight, EyeOff, Info, Loader2, Lock, Sparkles } from "lucide-react";
import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { Logo } from "../components/Logo";
import { ThemeToggle } from "../components/ThemeToggle";
import { SOURCES, SourceIcon, type SourceKey } from "../components/SourceIcon";

export function Login({ onLogin }: { onLogin: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    let mail = email.trim().toLowerCase();
    if (mail && !mail.includes("@")) mail += "@campus.lmu.de";
    setBusy(true);
    try {
      await api.login(mail, password);
      setPassword("");
      onLogin();
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : "Anmeldung fehlgeschlagen.");
    } finally {
      setBusy(false);
    }
  };

  const src: SourceKey[] = ["web", "oc", "moodle", "telegram", "mail"];
  return (
    <div className="relative flex min-h-dvh flex-col">
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[520px] bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.14),transparent_65%)] dark:bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.2),transparent_65%)]" />
      <div className="flex justify-end p-4"><ThemeToggle /></div>
      <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-5 pb-16">
        <div className="mb-10 text-center">
          <Logo size="xl" />
          <p className="mt-4 text-balance text-[17px] leading-relaxed text-zinc-500 dark:text-zinc-400">
            Alles fürs Medizinstudium an der LMU – an einem Ort durchsuchbar.
          </p>
          <div className="mt-5 flex items-center justify-center gap-1.5">
            {src.map((k) => <span key={k} title={SOURCES[k].label}><SourceIcon k={k} size="sm" /></span>)}
          </div>
        </div>

        <form onSubmit={submit} className="space-y-3 rounded-3xl border border-zinc-200/80 bg-white/90 p-6 shadow-[0_8px_40px_-12px_rgba(0,0,0,0.12)] backdrop-blur dark:border-zinc-800 dark:bg-zinc-900/70">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-zinc-700 dark:text-zinc-300">LMU-Mailadresse</span>
            <input type="text" inputMode="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)}
              placeholder="vorname.nachname@campus.lmu.de"
              className="h-12 w-full rounded-xl border border-zinc-200 bg-white px-4 text-[15px] outline-none transition placeholder:text-zinc-400 focus:border-accent-400 focus:ring-4 focus:ring-accent-500/10 dark:border-zinc-700 dark:bg-zinc-950" />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-zinc-700 dark:text-zinc-300">Passwort</span>
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)}
              placeholder="Dein LMU-Passwort"
              className="h-12 w-full rounded-xl border border-zinc-200 bg-white px-4 text-[15px] outline-none transition placeholder:text-zinc-400 focus:border-accent-400 focus:ring-4 focus:ring-accent-500/10 dark:border-zinc-700 dark:bg-zinc-950" />
          </label>
          {err && <div role="alert" className="animate-fade-in rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
          <button type="submit" disabled={busy}
            className="mt-2 flex h-12 w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-accent-600 text-[15px] font-semibold text-white shadow-sm transition hover:bg-accent-700 disabled:opacity-70">
            {busy ? <><Loader2 className="h-4 w-4 animate-spin" /> Wird geprüft …</> : <>Anmelden <ArrowRight className="h-4 w-4" /></>}
          </button>
        </form>

        <ul className="mt-6 space-y-2.5 px-2 text-[13px] leading-snug text-zinc-500 dark:text-zinc-400">
          <li className="flex gap-2.5"><Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" />Dein Passwort wird verschlüsselt gespeichert und nur während deiner Anfragen genutzt.</li>
          <li className="flex gap-2.5"><EyeOff className="mt-0.5 h-3.5 w-3.5 shrink-0" />Deine Mails, Noten und Telegram-Gruppen siehst nur du. Geteilt werden nur Inhalte, die alle Medizinstudierenden ohnehin sehen dürfen.</li>
          <li className="flex gap-2.5"><Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0" />Antworten schreibt eine KI (Claude von Anthropic). Dafür gehen deine Frage, passende Quellen-Ausschnitte und – bei persönlichen Fragen – die nötigen eigenen Daten (z. B. Noten, Termine, passende Mails) an Anthropic. Abschaltbar im Kontomenü.</li>
          <li className="flex gap-2.5"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />Studentisches Projekt – kein offizielles Angebot der LMU.</li>
        </ul>
      </main>
      <footer className="flex justify-center gap-5 pb-6 text-xs text-zinc-400">
        <a href="https://lmu-mail.alexanderfesl.com/datenschutz" className="hover:text-zinc-600 dark:hover:text-zinc-300">Datenschutz</a>
        <a href="https://lmu-mail.alexanderfesl.com/impressum" className="hover:text-zinc-600 dark:hover:text-zinc-300">Impressum</a>
      </footer>
    </div>
  );
}
