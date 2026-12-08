import { Euro, Loader2, MessageSquareWarning, Search, ThumbsDown, ThumbsUp, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { Header } from "../components/Header";
import { Card } from "../components/ui/card";
import { api, type AdminStats, type FeatureRequest, type Me } from "../lib/api";
import { navigate } from "../lib/router";
import { cn } from "../lib/utils";

const STATUSES = ["offen", "geplant", "in Arbeit", "erledigt", "abgelehnt"];
const fmtTs = (ts: number) => new Date(ts * 1000).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Betreiber-Dashboard: Nutzung, Suchen ohne Treffer, Feedback, Wuensche, KI-Kosten (nur fuer admin_emails). */
export function AdminPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [s, setS] = useState<AdminStats | null>(null);
  const [err, setErr] = useState("");
  const load = () => api.admin().then(setS).catch((e) => setErr(e instanceof Error ? e.message : "Fehler"));
  useEffect(() => { load(); }, []);

  const up = s?.feedback_counts.find((f) => f.rating === 1)?.n ?? 0;
  const down = s?.feedback_counts.find((f) => f.rating === -1)?.n ?? 0;
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-6xl px-5 pb-24 pt-10">
        <h1 className="text-3xl font-semibold tracking-tight">Dashboard</h1>
        <p className="mt-1 text-sm text-zinc-500">Nur für Betreiber sichtbar. Suchen und Feedback sind anonym, persönliche Fragen werden nicht im Klartext protokolliert.</p>
        {err && <p className="mt-6 text-rose-600">{err}</p>}
        {!s && !err && <div className="mt-10 flex justify-center"><Loader2 className="h-6 w-6 animate-spin text-zinc-300" /></div>}
        {s && (
          <>
            <div className="mt-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Kpi icon={Users} label="Konten gesamt" value={s.users_total} sub={`${s.users_web_7d} aktiv im Web (7 Tage)`} />
              <Kpi icon={Search} label="Suchen heute" value={s.searches_today} sub={`${s.searches_7d} in 7 Tagen`} />
              <Kpi icon={ThumbsUp} label="Feedback (30 Tage)" value={`${up} / ${down}`} sub="hilfreich / nicht hilfreich" />
              <Kpi icon={Euro} label="KI-Kosten (30 Tage)" value={`$${s.ai_cost_total_30d.toFixed(2)}`} sub={`${s.ai_cost.reduce((a, d) => a + d.answers, 0)} Antworten`} />
            </div>

            <div className="mt-6 grid gap-4 lg:grid-cols-2">
              <QueryList title="Häufigste Suchen (30 Tage)" rows={s.top_queries} />
              <QueryList title="Suchen ohne Treffer (30 Tage)" rows={s.zero_hits} warn />
            </div>

            <Card className="mt-4 p-5">
              <h2 className="mb-3 flex items-center gap-2 font-semibold"><MessageSquareWarning className="h-4 w-4 text-rose-500" /> Feedback (negativ zuerst)</h2>
              {s.feedback.length === 0 ? <p className="text-sm text-zinc-500">Noch kein Feedback.</p> : (
                <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                  {s.feedback.map((f, i) => (
                    <li key={i} className="flex gap-3 py-2.5 text-sm">
                      <span className="w-5 shrink-0 pt-0.5">{f.rating === 1 ? <ThumbsUp className="h-4 w-4 text-emerald-500" /> : f.rating === -1 ? <ThumbsDown className="h-4 w-4 text-rose-500" /> : <MessageSquareWarning className="h-4 w-4 text-zinc-400" />}</span>
                      <div className="min-w-0 flex-1">
                        {f.query && <button onClick={() => navigate(`/?${new URLSearchParams({ q: f.query })}`)} className="cursor-pointer font-medium hover:underline">{f.query}</button>}
                        {f.comment && <p className="whitespace-pre-line text-zinc-600 dark:text-zinc-400">{f.comment}</p>}
                      </div>
                      <span className="shrink-0 text-xs text-zinc-400">{f.kind} · {fmtTs(f.ts)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card className="mt-4 p-5">
              <h2 className="mb-3 font-semibold">Wünsche</h2>
              {s.requests.length === 0 ? <p className="text-sm text-zinc-500">Noch keine Wünsche.</p> : (
                <ul className="space-y-3">{s.requests.map((r) => <RequestRow key={r.id} r={r} onSaved={load} />)}</ul>
              )}
            </Card>

            <Card className="mt-4 p-5">
              <h2 className="mb-3 font-semibold">KI-Kosten pro Tag</h2>
              <CostBars rows={s.ai_cost} />
            </Card>
          </>
        )}
      </main>
    </div>
  );
}

function Kpi({ icon: Icon, label, value, sub }: { icon: typeof Users; label: string; value: string | number; sub: string }) {
  return (
    <Card className="p-4">
      <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-zinc-400"><Icon className="h-3.5 w-3.5" /> {label}</div>
      <div className="mt-1.5 text-2xl font-semibold tabular-nums">{value}</div>
      <div className="text-xs text-zinc-500">{sub}</div>
    </Card>
  );
}

function QueryList({ title, rows, warn }: { title: string; rows: { query: string; n: number }[]; warn?: boolean }) {
  const max = Math.max(1, ...rows.map((r) => r.n));
  return (
    <Card className="p-5">
      <h2 className="mb-3 font-semibold">{title}</h2>
      {rows.length === 0 ? <p className="text-sm text-zinc-500">Noch keine Daten.</p> : (
        <ul className="space-y-1.5">
          {rows.map((r) => (
            <li key={r.query} className="relative overflow-hidden rounded-lg px-2.5 py-1 text-sm">
              <span className={cn("absolute inset-y-0 left-0 rounded-lg", warn ? "bg-amber-100/70 dark:bg-amber-500/10" : "bg-accent-100/60 dark:bg-accent-500/10")} style={{ width: `${(r.n / max) * 100}%` }} />
              <span className="relative flex justify-between gap-3">
                <button onClick={() => navigate(`/?${new URLSearchParams({ q: r.query })}`)} className="cursor-pointer truncate text-left hover:underline">{r.query}</button>
                <span className="shrink-0 tabular-nums text-zinc-500">{r.n}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function RequestRow({ r, onSaved }: { r: FeatureRequest; onSaved: () => void }) {
  const [status, setStatus] = useState(r.status);
  const [answer, setAnswer] = useState(r.answer || "");
  const [busy, setBusy] = useState(false);
  const dirty = status !== r.status || answer !== (r.answer || "");
  async function save() {
    setBusy(true);
    try { await api.adminRequest(r.id, status, answer); onSaved(); } finally { setBusy(false); }
  }
  return (
    <li className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="rounded-md bg-zinc-100 px-1.5 text-xs font-semibold tabular-nums dark:bg-zinc-800">▲ {r.votes}</span>
        <span className="font-medium">{r.title}</span>
        <span className="text-xs text-zinc-400">{fmtTs(r.ts)}</span>
      </div>
      {r.body && <p className="mt-1 whitespace-pre-line text-sm text-zinc-600 dark:text-zinc-400">{r.body}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-900">
          {STATUSES.map((x) => <option key={x}>{x}</option>)}
        </select>
        <input value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Antwort (für alle sichtbar, optional)"
          className="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1 text-sm dark:border-zinc-700 dark:bg-zinc-900" />
        <button onClick={save} disabled={!dirty || busy} className="cursor-pointer rounded-lg bg-accent-600 px-3 py-1 text-sm font-medium text-white disabled:opacity-40">Speichern</button>
      </div>
    </li>
  );
}

function CostBars({ rows }: { rows: { day: string; answers: number; usd: number }[] }) {
  if (!rows.length) return <p className="text-sm text-zinc-500">Noch keine KI-Antworten.</p>;
  const data = [...rows].reverse();
  const max = Math.max(0.01, ...data.map((d) => d.usd));
  return (
    <div className="flex h-36 items-end gap-1">
      {data.map((d) => (
        <div key={d.day} className="group relative flex flex-1 flex-col items-center justify-end" title={`${d.day}: $${d.usd.toFixed(2)} · ${d.answers} Antworten`}>
          <div className="w-full max-w-6 rounded-t bg-gradient-to-t from-accent-500 to-violet-400" style={{ height: `${Math.max(3, (d.usd / max) * 120)}px` }} />
          <span className="mt-1 text-[9px] tabular-nums text-zinc-400">{d.day.slice(8)}.</span>
        </div>
      ))}
    </div>
  );
}
