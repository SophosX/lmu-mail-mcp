import { ArrowRight, Bot } from "lucide-react";
import { Header } from "../components/Header";
import { Link } from "../components/ui/link";
import { Overview } from "../components/Overview";
import type { Me } from "../lib/api";

/** Eigener Tab "Fuer dich": persoenlicher Ueberblick fuer den Studienabschnitt. */
export function ForYouPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-4xl px-5 pb-24 pt-10">
        <h1 className="text-3xl font-semibold tracking-tight">Für dich gerade wichtig</h1>
        <p className="mt-2 mb-6 text-zinc-500">Deine nächsten Termine, Prüfungen und Fristen für deinen Studienabschnitt, dazu Neues aus deinen Kursen. Nur Kommendes, live aus Stundenplan, Moodle und den offiziellen Seiten.</p>
        <Overview />
        <Link to="/assistenten" className="group mt-10 flex items-center gap-4 rounded-2xl border border-zinc-200/80 bg-gradient-to-r from-accent-50/80 to-violet-50/60 p-4 transition hover:border-accent-300 dark:border-zinc-800 dark:from-accent-500/10 dark:to-violet-500/5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-accent-500 to-violet-500 text-white"><Bot className="h-5 w-5" /></span>
          <div className="min-w-0 flex-1">
            <div className="font-semibold">studi. auch in Claude, ChatGPT & Co. nutzen</div>
            <div className="text-sm text-zinc-500">Verbinde deinen KI-Assistenten – dann kann er Mails, Stundenplan, Noten, Moodle und Fristen direkt im Chat nutzen.</div>
          </div>
          <ArrowRight className="h-4 w-4 shrink-0 text-zinc-400 transition group-hover:translate-x-0.5 group-hover:text-accent-600" />
        </Link>
      </main>
    </div>
  );
}
