import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import { SOURCES, SourceIcon, type SourceKey } from "./SourceIcon";
import { cn } from "../lib/utils";

const ORDER: SourceKey[] = ["web", "oc", "moodle", "drive", "altfragen", "telegram", "mail"];
const VERB: Record<SourceKey, string> = {
  web: "Webseiten von LMU, Fakultät & Fachschaft", oc: "OC-Campusportal", moodle: "deine Moodle-Kurse",
  altfragen: "Altfragen", telegram: "deine Telegram-Gruppen", mail: "dein Postfach",
  drive: "Studi-Drive (Zusammenfassungen)", lsf: "LSF",
};

/** Live-Anzeige waehrend der Suche: Quellen leuchten nacheinander auf und haken sich ab, sobald sie fertig sind. */
export function SearchProgress({ q, mainDone, mailDone }: { q: string; mainDone: boolean; mailDone: boolean }) {
  const [lit, setLit] = useState(0);
  useEffect(() => {
    setLit(0);
    const t = setInterval(() => setLit((x) => Math.min(ORDER.length, x + 1)), 260);
    return () => clearInterval(t);
  }, [q]);
  const done = (k: SourceKey) => (k === "mail" ? mailDone : mainDone);
  const current = ORDER.find((k, i) => i < lit && !done(k)) ?? ORDER[Math.min(lit, ORDER.length - 1)];
  return (
    <div className="glow-border mb-8 animate-fade-in p-5">
      <div className="mb-4 flex items-center gap-3">
        <span className="ai-orb h-8 w-8 shrink-0" />
        <div className="min-w-0">
          <div className="text-[15px] font-semibold">Durchsuche deine Quellen …</div>
          <div key={current} className="ticker-in truncate text-[13px] text-zinc-500 dark:text-zinc-400">{VERB[current]}</div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {ORDER.map((k, i) => {
          const on = i < lit;
          const ok = on && done(k);
          return (
            <span key={k}
              className={cn("flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12.5px] font-medium transition-all duration-300",
                !on && "border-zinc-200 text-zinc-300 dark:border-zinc-800 dark:text-zinc-600",
                on && !ok && "pulse-ring border-accent-200 bg-accent-50 text-accent-700 dark:border-accent-500/30 dark:bg-accent-500/10 dark:text-accent-200",
                ok && "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300")}>
              {ok ? <Check className="pop h-3.5 w-3.5" strokeWidth={3} /> : <SourceIcon k={k} size="sm" className="h-4 w-4 bg-transparent" />}
              {SOURCES[k].label}
            </span>
          );
        })}
      </div>
    </div>
  );
}
