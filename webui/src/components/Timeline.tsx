import { CalendarClock, CalendarPlus } from "lucide-react";
import { downloadIcs } from "../lib/ics";
import type { TimelineItem } from "../lib/api";
import { docHref } from "./Results";
import { Link } from "./ui/link";

const MON = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const WD = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];

function rel(d: Date) {
  const days = Math.round((d.getTime() - new Date(new Date().toDateString()).getTime()) / 86400000);
  if (days <= 0) return "heute";
  if (days === 1) return "morgen";
  if (days < 14) return `in ${days} Tagen`;
  if (days < 60) return `in ${Math.round(days / 7)} Wochen`;
  return `in ${Math.round(days / 30)} Monaten`;
}

export function Timeline({ items, q, compact }: { items: TimelineItem[]; q: string; compact?: boolean }) {
  if (!items.length) return null;
  return (
    <section className="mb-7 animate-fade-in">
      <h2 className="mb-3 flex items-center gap-2 text-[15px] font-semibold">
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-400"><CalendarClock className="h-4 w-4" /></span>
        Kommende Termine
        <span className="text-xs font-normal text-zinc-400">aus den Quellen</span>
      </h2>
      <ol className="relative space-y-1">
        {items.map((it, i) => {
          const d = new Date(it.date + "T12:00:00");
          return (
            <li key={i} className="group relative flex gap-4 rounded-xl p-2 transition hover:bg-zinc-50 dark:hover:bg-zinc-900/60">
              <div className="flex w-14 shrink-0 flex-col items-center rounded-xl border border-zinc-200 bg-white py-1.5 leading-none dark:border-zinc-800 dark:bg-zinc-900">
                <span className="text-[10px] font-semibold uppercase tracking-wide text-rose-500">{MON[d.getMonth()]}</span>
                <span className="mt-0.5 text-lg font-semibold tabular-nums">{d.getDate()}</span>
                <span className="mt-0.5 text-[10px] text-zinc-400">{WD[d.getDay()]}{d.getFullYear() !== new Date().getFullYear() ? ` · ${d.getFullYear()}` : ""}</span>
              </div>
              <div className="min-w-0 pt-0.5">
                <p className={compact ? "line-clamp-2 text-sm leading-snug text-zinc-700 dark:text-zinc-300" : "line-clamp-3 text-[14.5px] leading-snug text-zinc-700 dark:text-zinc-300"}>{it.text}</p>
                <div className="mt-1 flex items-center gap-2 text-xs text-zinc-400">
                  <span className="font-medium text-emerald-600 dark:text-emerald-400">{rel(d)}</span>
                  <span>·</span>
                  <Link to={docHref(it.url, q)} className="truncate hover:text-zinc-700 hover:underline dark:hover:text-zinc-200">{it.title.split(" › ").pop()}</Link>
                  <span>·</span>
                  <button onClick={() => downloadIcs(it.date, it.text.slice(0, 90), it.text, it.url)} title="In Kalender eintragen (.ics)"
                    className="inline-flex shrink-0 cursor-pointer items-center gap-1 hover:text-zinc-700 dark:hover:text-zinc-200"><CalendarPlus className="h-3 w-3" />Kalender</button>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
