import { AlertCircle, BarChart3, CheckCircle2, CircleDashed, TrendingDown, TrendingUp } from "lucide-react";
import { Fragment } from "react";
import { cn } from "../lib/utils";

type Teil = { fach: string; punkte: number; max?: number | null; max_art?: string | null; median?: number | null; grenze?: number | null; note?: string | null };
type Pruefung = { name: string; datum?: string | null; status?: string | null; teile: Teil[] };
export type NotenData = { titel?: string; pruefungen: Pruefung[]; fazit?: string[]; offen?: string[] };

const num = (v: unknown) => (typeof v === "number" ? v : typeof v === "string" ? Number(v.replace(",", ".")) : NaN);
const fmt = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1).replace(".", ","));

/** Analyse-Karte fuer Pruefungsergebnisse: Balken erreicht/max, Median-Marke, Bestehensgrenze, Fazit. */
export function NotenCard({ data }: { data: NotenData }) {
  const all = data.pruefungen.flatMap((p) => p.teile.map((t) => ({ ...t, p: num(t.punkte), m: num(t.max ?? NaN) })));
  const rated = all.filter((t) => t.m >= 5 && !isNaN(t.p));      // Mini-Teilleistungen (2/2) nicht als "staerkstes Fach"
  const best = rated.length ? rated.reduce((a, b) => (a.p / a.m >= b.p / b.m ? a : b)) : null;
  const worst = rated.length > 1 ? rated.reduce((a, b) => (a.p / a.m <= b.p / b.m ? a : b)) : null;
  return (
    <div className="my-4 overflow-hidden rounded-2xl border border-zinc-200/80 bg-white shadow-[0_1px_3px_rgba(0,0,0,0.04)] dark:border-zinc-800 dark:bg-zinc-900/60">
      <div className="flex items-center gap-2.5 border-b border-zinc-100 bg-gradient-to-r from-accent-50/70 to-transparent px-5 py-3.5 dark:border-zinc-800 dark:from-accent-500/10">
        <BarChart3 className="h-4 w-4 text-accent-600 dark:text-accent-300" />
        <h3 className="text-[15px] font-semibold">{data.titel || "Deine Ergebnisse"}</h3>
        <span className="ml-auto text-xs text-zinc-400">{all.length} {all.some((t) => !isNaN(t.p)) ? "Teilleistungen" : "Leistungen"}</span>
      </div>
      {(best || worst) && (
        <div className="grid grid-cols-2 gap-px border-b border-zinc-100 bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-800">
          {best && <Stat icon={TrendingUp} tone="green" label="Stärkstes Fach" value={best.fach} sub={`${Math.round((best.p / best.m) * 100)} %`} />}
          {worst && <Stat icon={TrendingDown} tone="amber" label="Ausbaufähig" value={worst.fach} sub={`${Math.round((worst.p / worst.m) * 100)} %`} />}
        </div>
      )}
      <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
        {data.pruefungen.map((p, i) => (
          <div key={i} className="px-5 py-4">
            <div className="mb-3 flex flex-wrap items-baseline gap-x-2">
              <span className="font-semibold">{p.name}</span>
              {p.datum && <span className="text-xs text-zinc-400">{p.datum}</span>}
              {p.status && <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", p.status.startsWith("vorl") ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300" : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800")}>{p.status}</span>}
            </div>
            <div className={p.teile.every((t) => isNaN(num(t.punkte))) ? "space-y-2" : "space-y-3"}>
              {p.teile.map((t, j) => <Bar key={j} t={t} />)}
            </div>
          </div>
        ))}
      </div>
      {((data.fazit?.length ?? 0) > 0 || (data.offen?.length ?? 0) > 0) && (
        <div className="space-y-1.5 border-t border-zinc-100 bg-zinc-50/60 px-5 py-3.5 text-[13.5px] dark:border-zinc-800 dark:bg-zinc-900">
          {data.fazit?.map((f, i) => <p key={i} className="flex gap-2 text-zinc-700 dark:text-zinc-300"><CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-500" />{f}</p>)}
          {data.offen?.map((f, i) => <p key={`o${i}`} className="flex gap-2 text-zinc-500"><CircleDashed className="mt-0.5 h-3.5 w-3.5 shrink-0" />{f}</p>)}
        </div>
      )}
    </div>
  );
}

function Stat({ icon: Icon, tone, label, value, sub }: { icon: typeof TrendingUp; tone: "green" | "amber"; label: string; value: string; sub: string }) {
  return (
    <div className="flex items-center gap-3 bg-white px-5 py-3 dark:bg-zinc-900">
      <span className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", tone === "green" ? "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-400" : "bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-400")}><Icon className="h-4 w-4" /></span>
      <div className="min-w-0">
        <div className="text-[11px] font-medium uppercase tracking-wide text-zinc-400">{label}</div>
        <div className="truncate text-sm font-semibold">{value} <span className="font-normal text-zinc-400">· {sub}</span></div>
      </div>
    </div>
  );
}

/** Nur Note, keine Punkte (z. B. LSF-Notenspiegel): Zeile mit farbiger Note statt Balken. */
function GradeRow({ t }: { t: Teil }) {
  const note = String(t.note ?? "").trim();
  const n = num(note);
  const tone = /nicht|^nb$|^5/i.test(note) ? "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300"
    : /bestanden|^b$|^be$/i.test(note) || n <= 2 ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
      : n >= 4 ? "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
        : "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200";
  return (
    <div className="flex items-baseline justify-between gap-3 text-[13px]">
      <span className="min-w-0 text-zinc-600 dark:text-zinc-300">{t.fach}</span>
      <span className={cn("shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums", tone)}>{note ? (isNaN(n) ? note : `Note ${note}`) : "–"}</span>
    </div>
  );
}

function Bar({ t }: { t: Teil }) {
  const p = num(t.punkte), m = num(t.max ?? NaN), med = num(t.median ?? NaN), g = num(t.grenze ?? NaN);
  if (isNaN(p)) return <GradeRow t={t} />;
  const scale = m > 0 ? m : Math.max(p, isNaN(med) ? 0 : med, isNaN(g) ? 0 : g) * 1.25 || 1;
  const pct = Math.min(100, (p / scale) * 100);
  // Farbe: unter Bestehensgrenze rot, sonst nach Jahrgangs-Median gruen/orange, ohne Vergleich neutral
  const color = !isNaN(g) && p < g ? "from-rose-400 to-rose-500"
    : !isNaN(med) ? (p >= med ? "from-emerald-400 to-emerald-500" : "from-amber-300 to-amber-500")
      : !isNaN(g) ? "from-emerald-400 to-emerald-500" : "from-accent-400 to-violet-500";
  return (
    <div className="text-[13px]">
      <div className="mb-1 flex items-baseline justify-between gap-3">
        <span className="min-w-0 truncate text-zinc-600 dark:text-zinc-300" title={t.fach}>{t.fach}</span>
        <span className="shrink-0 whitespace-nowrap text-right font-medium tabular-nums">
          {fmt(p)}{m > 0 && <span className="font-normal text-zinc-400" title={t.max_art && t.max_art !== "erreichbar" ? `Maximum: ${t.max_art}` : undefined}> / {fmt(m)}{t.max_art && t.max_art !== "erreichbar" ? "*" : ""}</span>}
          {m > 0 && <span className="ml-1.5 text-xs text-zinc-400">{Math.round((p / m) * 100)} %</span>}
          {t.note && <span className="ml-1.5 rounded bg-zinc-100 px-1.5 py-0.5 text-xs dark:bg-zinc-800">Note {t.note}</span>}
          {!isNaN(med) && <span className={cn("ml-1.5 text-xs", p >= med ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400")}>{p >= med ? "≥" : "<"} Median</span>}
        </span>
      </div>
      <div className="relative h-2 rounded-full bg-zinc-100 dark:bg-zinc-800">
        <div className={cn("h-full rounded-full bg-gradient-to-r transition-all duration-700", color)} style={{ width: `${pct}%` }} />
        {!isNaN(med) && <span title={`Median Jahrgang: ${fmt(med)}`} className="absolute -top-1 h-4 w-0.5 rounded bg-zinc-500/70 dark:bg-zinc-300/70" style={{ left: `${Math.min(100, (med / scale) * 100)}%` }} />}
        {!isNaN(g) && <span title={`Bestehensgrenze: ${fmt(g)}`} className="absolute -top-1 h-4 w-0.5 rounded bg-rose-500" style={{ left: `${Math.min(100, (g / scale) * 100)}%` }} />}
      </div>
    </div>
  );
}

export function NotenLegend({ data }: { data: NotenData }) {
  const t = data.pruefungen.flatMap((p) => p.teile);
  const arts = [...new Set(t.map((x) => x.max_art).filter((a): a is string => !!a && a !== "erreichbar"))];
  const best = arts.length > 0;
  const med = t.some((x) => x.median != null);
  const g = t.some((x) => x.grenze != null);
  if (!best && !med && !g) return null;
  return (
    <p className="-mt-2 mb-3 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-zinc-400">
      {med && <span className="flex items-center gap-1"><span className="h-3 w-0.5 rounded bg-zinc-500/70" /> Median Jahrgang (anonym)</span>}
      {g && <span className="flex items-center gap-1"><span className="h-3 w-0.5 rounded bg-rose-500" /> Bestehensgrenze</span>}
      {best && <span>* Maximum nicht in dieser Liste angegeben – Herkunft: {arts.join(", ")} (kann abweichen)</span>}
    </p>
  );
}

/** Markdown-Tabelle (| a | b |) als gestaltete Tabelle; Zellen mit Inline-Formatierung. */
export function MdTable({ lines, cell }: { lines: string[]; cell: (s: string) => React.ReactNode }) {
  const rows = lines.map((l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
  const head = rows[0];
  const body = rows.slice(1).filter((r) => !r.every((c) => /^:?-{2,}:?$/.test(c) || c === ""));
  return (
    <div className="my-4 overflow-x-auto rounded-2xl border border-zinc-200/80 dark:border-zinc-800">
      <table className="w-full text-left text-[13.5px]">
        <thead className="bg-zinc-50 text-xs uppercase tracking-wide text-zinc-500 dark:bg-zinc-900 dark:text-zinc-400">
          <tr>{head.map((h, i) => <th key={i} className="px-4 py-2.5 font-semibold">{cell(h)}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {body.map((r, i) => (
            <tr key={i} className="transition-colors hover:bg-zinc-50/70 dark:hover:bg-zinc-900/50">
              {r.map((c, j) => <td key={j} className={cn("px-4 py-2.5 align-top", j === 0 ? "font-medium text-zinc-800 dark:text-zinc-100" : "text-zinc-600 dark:text-zinc-300")}>{cell(c)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BuildingCard() {
  return (
    <div className="my-4 flex items-center gap-3 rounded-2xl border border-dashed border-accent-200 px-5 py-4 text-sm text-accent-700 dark:border-accent-500/30 dark:text-accent-300">
      <span className="ai-orb h-5 w-5" /> erstellt die Übersicht …
    </div>
  );
}

export function BrokenCard() {
  return <div className="my-3 flex items-center gap-2 text-xs text-zinc-400"><AlertCircle className="h-3.5 w-3.5" /> Übersicht konnte nicht dargestellt werden.</div>;
}

export { Fragment };
