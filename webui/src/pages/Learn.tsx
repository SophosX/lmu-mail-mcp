import { ArrowLeft, Check, ChevronLeft, ChevronRight, Download, FileText, Layers, ListChecks, Loader2, RotateCcw, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Header } from "../components/Header";
import { docHref } from "../components/Results";
import { api, ApiError, type LearnResult, type Me } from "../lib/api";
import { navigate, useLocation } from "../lib/router";
import { cn } from "../lib/utils";

const MODES = [
  { k: "karten", label: "Lernkarten", icon: Layers },
  { k: "quiz", label: "Quiz", icon: ListChecks },
  { k: "zusammenfassung", label: "Zusammenfassung", icon: FileText },
] as const;
const cache = new Map<string, LearnResult>();

function Cards({ data }: { data: LearnResult }) {
  const cards = data.karten ?? [];
  const [i, setI] = useState(0);
  const [flip, setFlip] = useState(false);
  const [known, setKnown] = useState<Set<number>>(new Set());
  if (!cards.length) return <p className="text-zinc-500">Keine Karten erstellt.</p>;
  const c = cards[i];
  const go = (d: number) => { setFlip(false); setI((x) => (x + d + cards.length) % cards.length); };
  return (
    <div>
      <div className="mb-3 flex items-center justify-between text-sm text-zinc-500">
        <span>Karte {i + 1} von {cards.length}</span>
        <span>{known.size} gewusst</span>
      </div>
      <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800"><div className="h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${(known.size / cards.length) * 100}%` }} /></div>
      <button onClick={() => setFlip(!flip)}
        className={cn("flex min-h-64 w-full cursor-pointer flex-col items-center justify-center rounded-3xl border p-8 text-center shadow-sm transition-all",
          flip ? "border-accent-200 bg-accent-50/60 dark:border-accent-500/30 dark:bg-accent-500/10" : "border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900")}>
        <span className="mb-3 text-xs font-semibold uppercase tracking-wider text-zinc-400">{flip ? "Antwort" : "Frage"}</span>
        <span className={cn("text-balance leading-relaxed", flip ? "text-[17px] text-zinc-800 dark:text-zinc-100" : "text-xl font-semibold")}>{flip ? c.hinten : c.vorne}</span>
        {!flip && <span className="mt-6 text-xs text-zinc-400">Tippen zum Umdrehen</span>}
      </button>
      <div className="mt-4 flex items-center justify-between gap-2">
        <button onClick={() => go(-1)} className="rounded-xl p-2.5 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"><ChevronLeft className="h-5 w-5" /></button>
        <div className="flex gap-2">
          <button onClick={() => { known.delete(i); setKnown(new Set(known)); go(1); }} className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-zinc-200 px-4 py-2 text-sm font-medium hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900"><RotateCcw className="h-4 w-4" /> Nochmal</button>
          <button onClick={() => { setKnown(new Set(known).add(i)); go(1); }} className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"><Check className="h-4 w-4" /> Gewusst</button>
        </div>
        <button onClick={() => go(1)} className="rounded-xl p-2.5 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"><ChevronRight className="h-5 w-5" /></button>
      </div>
    </div>
  );
}

function Quiz({ data }: { data: LearnResult }) {
  const qs = data.fragen ?? [];
  const [i, setI] = useState(0);
  const [pick, setPick] = useState<number | null>(null);
  const [right, setRight] = useState(0);
  const [done, setDone] = useState(false);
  if (!qs.length) return <p className="text-zinc-500">Keine Fragen erstellt.</p>;
  if (done)
    return (
      <div className="rounded-3xl border border-zinc-200 p-10 text-center dark:border-zinc-800">
        <div className="text-5xl font-bold tracking-tight">{right}/{qs.length}</div>
        <p className="mt-2 text-zinc-500">{right === qs.length ? "Perfekt!" : right >= qs.length * 0.7 ? "Gut gemacht!" : "Da geht noch was – nochmal?"}</p>
        <button onClick={() => { setI(0); setPick(null); setRight(0); setDone(false); }} className="mt-6 inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-accent-600 px-4 py-2 text-sm font-semibold text-white hover:bg-accent-700"><RotateCcw className="h-4 w-4" /> Nochmal</button>
      </div>
    );
  const f = qs[i];
  return (
    <div>
      <div className="mb-3 text-sm text-zinc-500">Frage {i + 1} von {qs.length} · {right} richtig</div>
      <p className="mb-4 text-lg font-semibold leading-snug">{f.frage}</p>
      <div className="space-y-2">
        {f.antworten.map((a, k) => {
          const state = pick === null ? "" : k === f.richtig ? "ok" : k === pick ? "bad" : "";
          return (
            <button key={k} disabled={pick !== null} onClick={() => { setPick(k); if (k === f.richtig) setRight((r) => r + 1); }}
              className={cn("flex w-full cursor-pointer items-center gap-3 rounded-xl border px-4 py-3 text-left text-[15px] transition disabled:cursor-default",
                state === "ok" ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-500/10 dark:text-emerald-200"
                  : state === "bad" ? "border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200"
                    : "border-zinc-200 hover:border-zinc-300 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900")}>
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-current text-xs font-semibold opacity-60">{"ABCD"[k]}</span>
              <span className="flex-1">{a}</span>
              {state === "ok" && <Check className="h-4 w-4" />}{state === "bad" && <X className="h-4 w-4" />}
            </button>
          );
        })}
      </div>
      {pick !== null && (
        <div className="mt-4 animate-fade-in">
          {f.erklaerung && <p className="rounded-xl bg-zinc-50 px-4 py-3 text-sm text-zinc-600 dark:bg-zinc-900 dark:text-zinc-300">{f.erklaerung}</p>}
          <button onClick={() => { if (i + 1 >= qs.length) setDone(true); else { setI(i + 1); setPick(null); } }}
            className="mt-3 inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-zinc-900 px-4 py-2 text-sm font-semibold text-white hover:bg-zinc-700 dark:bg-white dark:text-zinc-900">
            {i + 1 >= qs.length ? "Ergebnis" : "Weiter"} <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  );
}

function Summary({ data }: { data: LearnResult }) {
  return (
    <div className="space-y-6">
      {(data.kernaussagen?.length ?? 0) > 0 && (
        <div className="rounded-2xl bg-accent-50/60 p-5 dark:bg-accent-500/10">
          <h3 className="mb-2 text-sm font-semibold uppercase tracking-wider text-accent-700 dark:text-accent-300">Das Wichtigste</h3>
          <ul className="space-y-1.5">{data.kernaussagen!.map((k, i) => <li key={i} className="flex gap-2.5 text-[15px] leading-relaxed"><span className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent-500" />{k}</li>)}</ul>
        </div>
      )}
      {(data.abschnitte ?? []).map((a, i) => (
        <div key={i}>
          <h3 className="mb-2 font-semibold">{a.ueberschrift}</h3>
          <ul className="space-y-1.5">{a.punkte.map((p, j) => <li key={j} className="flex gap-2.5 text-[15px] leading-relaxed text-zinc-700 dark:text-zinc-300"><span className="mt-2.5 h-1 w-1 shrink-0 rounded-full bg-zinc-400" />{p}</li>)}</ul>
        </div>
      ))}
    </div>
  );
}

export function LearnPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const { params } = useLocation();
  const url = params.get("url") || "";
  const mode = params.get("mode") || "karten";
  const [data, setData] = useState<LearnResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const key = `${url}|${mode}`;
    setErr(null);
    const c = cache.get(key);
    if (c) { setData(c); return; }
    setData(null);
    api.learn(url, mode).then((d) => { cache.set(key, d); setData(d); })
      .catch((e) => setErr(e instanceof ApiError ? e.message : "Konnte kein Lernmaterial erstellen."));
  }, [url, mode]);
  useEffect(() => { document.title = `${data?.titel || "Lernen"} – studi.`; }, [data]);
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-2xl px-5 pb-24 pt-6">
        <button onClick={() => (history.length > 1 ? history.back() : navigate("/"))} className="mb-4 -ml-2 inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-2 py-1 text-sm text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-900"><ArrowLeft className="h-4 w-4" /> Zurück</button>
        <h1 className="text-balance text-2xl font-semibold tracking-tight">{data?.titel || "Lernen"}</h1>
        <div className="mt-2 flex flex-wrap gap-3 text-sm text-zinc-500">
          <a href={docHref(url, "")} onClick={(e) => { e.preventDefault(); navigate(docHref(url, "")); }} className="hover:text-zinc-900 hover:underline dark:hover:text-white">Original ansehen</a>
          <a href={api.fileUrl(url)} className="inline-flex items-center gap-1 hover:text-zinc-900 hover:underline dark:hover:text-white"><Download className="h-3.5 w-3.5" />Herunterladen</a>
          <span className="text-zinc-400">KI-erstellt aus dem Dokument – bitte mit dem Original abgleichen.</span>
        </div>
        <div className="mt-6 mb-6 inline-flex rounded-xl bg-zinc-100 p-1 dark:bg-zinc-900">
          {MODES.map((m) => (
            <button key={m.k} onClick={() => navigate(`/lernen?${new URLSearchParams({ url, mode: m.k })}`, true)}
              className={cn("inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium transition",
                mode === m.k ? "bg-white text-zinc-900 shadow-sm dark:bg-zinc-800 dark:text-white" : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200")}>
              <m.icon className="h-4 w-4" /> {m.label}
            </button>
          ))}
        </div>
        {err && <div className="rounded-2xl bg-rose-50 p-5 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
        {!data && !err && (
          <div className="flex flex-col items-center gap-3 py-20 text-zinc-500">
            <Loader2 className="h-6 w-6 animate-spin text-accent-500" />
            <p className="text-sm">Die KI liest das Dokument und erstellt {mode === "quiz" ? "Fragen" : mode === "karten" ? "Lernkarten" : "eine Zusammenfassung"} … (ca. 20–40 s)</p>
          </div>
        )}
        {data && mode === "karten" && <Cards data={data} />}
        {data && mode === "quiz" && <Quiz data={data} />}
        {data && mode === "zusammenfassung" && <Summary data={data} />}
      </main>
    </div>
  );
}
