import { ArrowUp, BookOpen, CalendarDays, Check, ChevronDown, Globe, GraduationCap, Loader2, Mail, MessageCircle, RotateCw, ScrollText, Search, Sparkles, Stethoscope } from "lucide-react";
import { FeedbackBar } from "./Feedback";
import { Fragment, useEffect, useRef, useState } from "react";
import { streamAnswer, type AiActions, type AiSource, type AiStatus } from "../lib/api";
import { cn } from "../lib/utils";
import { AiThinking } from "./AiThinking";
import { BrokenCard, BuildingCard, MdTable, NotenCard, NotenLegend, type NotenData } from "./RichBlocks";
import { SearchProgress } from "./SearchProgress";
import { docHref } from "./Results";
import { SourceIcon, sourceKey } from "./SourceIcon";
import { Link } from "./ui/link";

export function mailHref(s: AiSource, q: string) {
  return `/mail?${new URLSearchParams({ folder: s.mail!.folder, uid: String(s.mail!.uid), q })}`;
}

type Step = { key: string; label: string; done: boolean; summary?: string };
const STEP_ICON: Record<string, typeof Search> = {
  quellen: BookOpen, web: Globe, noten_oc: Stethoscope, noten_moodle: GraduationCap, stundenplan: CalendarDays,
  oc_kurse: Stethoscope, moodle_kurse: GraduationCap, moodle_termine: CalendarDays, mail_suche: Mail, mail_lesen: Mail,
  telegram_suche: MessageCircle, wissen_suche: Search, dokument_lesen: BookOpen, altfragen: ScrollText,
  oc_seite: Stethoscope, oc_kurs: Stethoscope, oc_ressource: Stethoscope, moodle_kursinhalt: GraduationCap,
  noten_lsf: GraduationCap, lsf_seite: GraduationCap,
};
export const PERSONAL_TOOLS = new Set(["noten_oc", "noten_moodle", "stundenplan", "oc_kurse", "moodle_kurse", "moodle_termine", "mail_suche", "mail_lesen", "telegram_suche", "oc_seite", "oc_kurs", "oc_ressource", "moodle_kursinhalt", "noten_lsf", "lsf_seite"]);

function Steps({ steps, running }: { steps: Step[]; running: boolean }) {
  const [open, setOpen] = useState(false);
  if (!steps.length) return null;
  if (!running && !open)
    return (
      <button onClick={() => setOpen(true)} className="mb-3 inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-zinc-100 px-2.5 py-1 text-[12px] font-medium text-zinc-500 transition hover:bg-zinc-200 hover:text-zinc-800 dark:bg-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-200">
        <Check className="h-3 w-3 text-emerald-500" /> {steps.length} {steps.length === 1 ? "Schritt" : "Schritte"} <ChevronDown className="h-3 w-3" />
      </button>
    );
  return (
    <ol className="relative mb-4 space-y-2 border-l border-zinc-200 pl-4 dark:border-zinc-800">
      {steps.map((st, i) => {
        const Icon = STEP_ICON[st.key] || Search;
        return (
          <li key={i} className="relative flex animate-fade-in items-center gap-2 text-[13px]">
            <span className={cn("absolute -left-[23px] flex h-[14px] w-[14px] items-center justify-center rounded-full ring-4 ring-white dark:ring-zinc-950",
              st.done ? "bg-emerald-500" : "bg-accent-500")}>
              {st.done ? <Check className="h-2.5 w-2.5 text-white" strokeWidth={3} /> : <span className="h-1.5 w-1.5 animate-ping rounded-full bg-white" />}
            </span>
            <Icon className={cn("h-3.5 w-3.5", st.done ? "text-zinc-400" : "text-accent-500")} />
            <span className={st.done ? "text-zinc-500 dark:text-zinc-400" : "font-medium text-zinc-800 dark:text-zinc-100"}>{st.label}</span>
            {st.summary && <span className="text-zinc-400">· {st.summary}</span>}
            {!st.done && <span className="shimmer-text text-zinc-400">…</span>}
          </li>
        );
      })}
      {!running && <li><button onClick={() => setOpen(false)} className="cursor-pointer text-[12px] text-zinc-400 hover:text-zinc-700">einklappen</button></li>}
    </ol>
  );
}

const answerCache = new Map<string, { sources: AiSource[]; text: string; t: number; actions: AiActions | null; steps: Step[] }>();

/** Mini-Markdown fuer KI-Antworten: **fett**, Stichpunkte "- ", Belege [n] als Nummern-Chips. */
function Inline({ text: raw, sources, q }: { text: string; sources: AiSource[]; q: string }) {
  // waehrend des Schreibens: unvollstaendiges **fett** nicht als Sternchen zeigen
  const text = (raw.match(/\*\*/g)?.length ?? 0) % 2 ? raw.replace(/\*\*(?!.*\*\*)/s, "") : raw;
  const parts = text.split(/(\*\*[^*]+\*\*|\[\d+\](?:\[\d+\])*)/g);
  return (
    <>
      {parts.map((p, i) => {
        if (p.startsWith("**") && p.endsWith("**") && p.length > 4)
          return <strong key={i} className="font-semibold text-zinc-900 dark:text-white">{p.slice(2, -2)}</strong>;
        if (/^\[\d+\]/.test(p))
          return (
            <span key={i} className="whitespace-nowrap">
              {[...p.matchAll(/\[(\d+)\]/g)].map((m) => {
                const s = sources.find((x) => x.n === Number(m[1]));
                const cls = "relative -top-px mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-md bg-zinc-100 px-1 align-middle text-[11px] font-semibold text-zinc-600 no-underline transition hover:bg-accent-100 hover:text-accent-700 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-accent-500/20";
                if (!s) return null;
                if (s.mail) return <Link key={m[1]} to={mailHref(s, q)} title={`Deine Mail: ${s.title}`} className={cls}>{m[1]}</Link>;
                if (s.scope === "telegram") return <span key={m[1]} title="Deine Telegram-Gruppen" className={cls}>{m[1]}</span>;
                return s.external ? (
                  <a key={m[1]} href={s.url} target="_blank" rel="noopener noreferrer" title={`${s.title} (Web-Suche)`} className={cls}>{m[1]}</a>
                ) : (
                  <Link key={m[1]} to={docHref(s.url, q)} title={s.title} className={cls}>{m[1]}</Link>
                );
              })}
            </span>
          );
        return <Fragment key={i}>{p}</Fragment>;
      })}
    </>
  );
}

function Rendered({ text, sources, q }: { text: string; sources: AiSource[]; q: string }) {
  // 1) Codebloecke (```studi-noten …```) als Karten, 2) Tabellen, 3) Absaetze/Stichpunkte
  type Block = { type: "p" | "ul" | "table" | "card" | "building"; lines: string[]; data?: NotenData | null };
  const blocks: Block[] = [];
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const fence = line.match(/^```\s*([\w-]*)/);
    if (fence) {
      const kind = fence[1];
      const body: string[] = [];
      let closed = false;
      for (i = i + 1; i < lines.length; i++) {
        if (lines[i].trim().startsWith("```")) { closed = true; break; }
        body.push(lines[i]);
      }
      if (!closed) { blocks.push({ type: "building", lines: [] }); continue; }
      if (kind === "studi-noten") {
        let data: NotenData | null = null;
        try { data = JSON.parse(body.join("\n")); } catch { data = null; }
        blocks.push({ type: "card", lines: [], data: data && Array.isArray(data.pruefungen) ? data : null });
      }
      continue;
    }
    if (!line) continue;
    if (line.startsWith("|")) {
      const last = blocks[blocks.length - 1];
      if (last?.type === "table") last.lines.push(line);
      else blocks.push({ type: "table", lines: [line] });
      continue;
    }
    const li = line.match(/^[-•*]\s+(.*)/);
    if (li) {
      const last = blocks[blocks.length - 1];
      if (last?.type === "ul") last.lines.push(li[1]);
      else blocks.push({ type: "ul", lines: [li[1]] });
    } else blocks.push({ type: "p", lines: [line] });
  }
  const cell = (c: string) => <Inline text={c} sources={sources} q={q} />;
  return (
    <div className="space-y-3 text-[15.5px] leading-[1.7] text-zinc-700 dark:text-zinc-300">
      {blocks.map((b, i) => {
        if (b.type === "building") return <BuildingCard key={i} />;
        if (b.type === "card") return b.data ? <div key={i}><NotenCard data={b.data} /><NotenLegend data={b.data} /></div> : <BrokenCard key={i} />;
        if (b.type === "table") return b.lines.length >= 2 ? <MdTable key={i} lines={b.lines} cell={cell} /> : <p key={i}>{cell(b.lines[0])}</p>;
        if (b.type === "p") return <p key={i}><Inline text={b.lines[0]} sources={sources} q={q} /></p>;
        return (
          <ul key={i} className="space-y-1.5">
            {b.lines.map((l, j) => (
              <li key={j} className="flex gap-2.5">
                <span className="mt-[11px] h-1 w-1 shrink-0 rounded-full bg-zinc-400" />
                <span><Inline text={l} sources={sources} q={q} /></span>
              </li>
            ))}
          </ul>
        );
      })}
    </div>
  );
}

type Turn = { q: string; text: string; sources: AiSource[]; state: "loading" | "searching" | "streaming" | "done" | "error"; err?: string };

function FollowUps({ q, first, firstSources }: { q: string; first: string; firstSources: AiSource[] }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const busy = turns.some((t) => t.state !== "done" && t.state !== "error");
  useEffect(() => setTurns([]), [q]);
  const ask = (fq: string) => {
    const history = [{ q, a: first }, ...turns.filter((t) => t.state === "done").map((t) => ({ q: t.q, a: t.text }))];
    const idx = turns.length;
    const upd = (f: (t: Turn) => Turn) => setTurns((ts) => ts.map((t, i) => (i === idx ? f(t) : t)));
    setTurns((ts) => [...ts, { q: fq, text: "", sources: [], state: "loading" }]);
    setInput("");
    streamAnswer(fq, {
      sources: (src) => upd((t) => ({ ...t, sources: src })),
      source: (src) => upd((t) => ({ ...t, sources: [...t.sources, src] })),
      searching: () => upd((t) => ({ ...t, state: "searching" })),
      tool: () => upd((t) => ({ ...t, state: t.state === "streaming" ? t.state : "searching" })),
      actions: () => {},
      delta: (d) => upd((t) => ({ ...t, state: "streaming", text: t.text + d })),
      done: () => upd((t) => ({ ...t, state: "done" })),
      fail: (m) => upd((t) => ({ ...t, state: "error", err: m })),
    }, new AbortController().signal, history);
  };
  void firstSources;
  return (
    <div className="mt-5 space-y-5">
      {turns.map((t, i) => (
        <div key={i} className="animate-fade-in">
          <div className="mb-2 flex justify-end"><span className="max-w-[85%] rounded-2xl rounded-br-md bg-zinc-100 px-3.5 py-2 text-[14.5px] dark:bg-zinc-800">{t.q}</span></div>
          {(t.state === "loading" || t.state === "searching") && (
            <div className="flex items-center gap-2 text-sm text-zinc-400"><Loader2 className="h-4 w-4 animate-spin" /> {t.state === "searching" ? "schaut nach …" : "denkt nach …"}</div>
          )}
          {t.state === "error" && <p className="text-sm text-zinc-500">{t.err}</p>}
          {t.text && <Rendered text={t.text} sources={t.sources} q={t.q} />}
          {t.state === "done" && t.sources.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {[...new Set([...t.text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])))].map((n) => {
                const s = t.sources.find((x) => x.n === n);
                if (!s) return null;
                const cls = "inline-flex max-w-[16rem] items-center gap-1.5 rounded-full border border-zinc-200 px-2.5 py-1 text-xs text-zinc-600 hover:border-zinc-300 hover:text-zinc-900 dark:border-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-100";
                const inner = <><span className="font-semibold text-zinc-400">{n}</span><span className="truncate">{s.title}</span></>;
                return s.external ? <a key={n} href={s.url} target="_blank" rel="noopener noreferrer" className={cls}>{inner}</a>
                  : <Link key={n} to={docHref(s.url, t.q)} className={cls}>{inner}</Link>;
              })}
            </div>
          )}
        </div>
      ))}
      <form onSubmit={(e) => { e.preventDefault(); const v = input.trim(); if (v.length >= 2 && !busy) ask(v); }}
        className="flex items-center gap-2 rounded-2xl border border-zinc-200 bg-white py-1.5 pl-4 pr-1.5 shadow-[0_1px_4px_rgba(0,0,0,0.04)] focus-within:border-accent-300 focus-within:shadow-[0_0_0_4px_rgba(99,102,241,0.1)] dark:border-zinc-800 dark:bg-zinc-900">
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Frage nachstellen …" aria-label="Nachfrage"
          className="min-w-0 flex-1 bg-transparent py-1.5 text-[15px] outline-none placeholder:text-zinc-400" />
        <button type="submit" disabled={busy || input.trim().length < 2} aria-label="Fragen"
          className="flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-xl bg-accent-600 text-white transition hover:bg-accent-700 disabled:cursor-default disabled:bg-zinc-200 dark:disabled:bg-zinc-800">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUp className="h-4 w-4" />}
        </button>
      </form>
    </div>
  );
}

export function AiAnswer({ q, ai, onCited, onActions, onPersonal, footer }: { q: string; ai: AiStatus; onCited: (urls: string[]) => void; onActions: (a: AiActions | null) => void; onPersonal?: (p: boolean) => void; footer?: React.ReactNode }) {
  const [sources, setSources] = useState<AiSource[]>([]);
  const [text, setText] = useState("");
  const [state, setState] = useState<"idle" | "loading" | "searching" | "streaming" | "done" | "error" | "empty">("idle");
  const [toolLabel, setToolLabel] = useState("");
  const [steps, setSteps] = useState<Step[]>([]);
  const [allSources, setAllSources] = useState(false);
  const [deep, setDeep] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(true);
  const [run, setRun] = useState(0);
  const body = useRef<HTMLDivElement>(null);
  const actionsRef = useRef<AiActions | null>(null);

  useEffect(() => {
    if (!ai.available || !ai.enabled) return;
    const c = answerCache.get(q);
    if (c && Date.now() - c.t < 15 * 60 * 1000 && run === 0 && !deep) {   // Zurueck-Navigation: nicht neu fragen
      setSources(c.sources); setText(c.text); setErr(""); setState("done"); setOpen(true); onActions(c.actions); setSteps(c.steps);
      onPersonal?.(c.steps.some((st) => PERSONAL_TOOLS.has(st.key)) || c.sources.some((x) => x.scope === "mail"));
      return;
    }
    const ac = new AbortController();
    setSources([]); setText(""); setErr(""); setState("loading"); setOpen(true); setToolLabel(""); setSteps([]); actionsRef.current = null; onActions(null); onPersonal?.(false);
    streamAnswer(q, {
      sources: (src) => {
        setSources(src);
        const mails = src.filter((x) => x.scope === "mail").length;
        const know = src.length - mails - src.filter((x) => x.scope === "telegram").length;
        const st: Step[] = [];
        if (know) st.push({ key: "quellen", label: `${know} Quellen gelesen`, done: true });
        if (mails) { st.push({ key: "mail_suche", label: "Postfach durchsucht", done: true, summary: mails === 1 ? "1 Mail" : `${mails} Mails` }); onPersonal?.(true); }
        setSteps(st);
      },
      source: (src) => setSources((x) => [...x, src]),
      searching: () => { setState("searching"); setSteps((s2) => [...s2, { key: "web", label: "sucht auf LMU-Seiten", done: false }]); },
      tool: (label, name) => {
        setToolLabel(label); setState((st) => (st === "streaming" ? st : "searching"));
        setSteps((s2) => [...s2.map((x) => ({ ...x, done: true })), { key: name, label: label.charAt(0).toUpperCase() + label.slice(1), done: false }]);
        if (PERSONAL_TOOLS.has(name)) onPersonal?.(true);
      },
      toolDone: (name, summary) => setSteps((s2) => s2.map((x) => (x.key === name && !x.done ? { ...x, done: true, summary } : x))),
      actions: (a) => { actionsRef.current = a; onActions(a); },
      delta: (t) => { setState("streaming"); setSteps((s2) => s2.map((x) => ({ ...x, done: true }))); setText((x) => x + t); },
      done: (d) => { setSteps((s2) => s2.map((x) => ({ ...x, done: true }))); setState(d.empty ? "empty" : "done"); },
      fail: (m) => { setErr(m); setState("error"); },
    }, ac.signal, undefined, deep);
    return () => ac.abort();
  }, [q, ai.available, ai.enabled, run, deep]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setDeep(false), [q]);

  useEffect(() => {   // zitierte Quellen in Zitier-Reihenfolge -> Trefferliste sortiert sie nach oben
    if (state !== "done") return;
    if (text) answerCache.set(q, { sources, text, t: answerCache.get(q)?.t ?? Date.now(), actions: actionsRef.current ?? answerCache.get(q)?.actions ?? null, steps });
    const nums = [...text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1]));
    const urls = [...new Set(nums)].map((n) => sources.find((x) => x.n === n)?.url).filter(Boolean) as string[];
    onCited(urls);
  }, [state]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!ai.available || !ai.enabled) return null;
  if (state === "empty") return null;

  const long = text.length > 700 && !text.includes("```studi-") && !/^\|/m.test(text);
  const citedNums = new Set([...text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])));
  const hiddenCount = sources.filter((x) => !citedNums.has(x.n)).length;
  return (
    <section className="mb-7 animate-fade-in">
      <div className="mb-3 flex items-center gap-2">
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-accent-500 to-violet-500 text-white shadow-sm"><Sparkles className="h-3.5 w-3.5" /></span>
        <h2 className="text-[15px] font-semibold">KI-Antwort</h2>
        {(state === "loading" || state === "searching" || state === "streaming") && (
          <span className="text-xs text-zinc-400">{state === "loading" ? `liest ${sources.length || ""} Quellen …` : state === "searching" ? (toolLabel ? `${toolLabel} …` : "sucht zusätzlich auf LMU-Seiten …") : "schreibt …"}</span>
        )}
      </div>

      <Steps steps={steps} running={state === "loading" || state === "searching"} />
      {state === "loading" && sources.length === 0 && <SearchProgress q={q} mainDone={false} mailDone={false} />}
      {(state === "searching" || (state === "loading" && sources.length > 0)) && <AiThinking sources={sources} label={state === "searching" ? (toolLabel || "sucht zusätzlich auf LMU-Seiten") : ""} />}
      {state === "error" && (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-zinc-50 px-4 py-3 text-sm text-zinc-500 dark:bg-zinc-900">
          <span>{err}</span>
          <button onClick={() => setRun((r) => r + 1)} className="flex shrink-0 cursor-pointer items-center gap-1 font-medium text-accent-700 hover:underline dark:text-accent-300"><RotateCw className="h-3.5 w-3.5" /> Nochmal</button>
        </div>
      )}
      {text && (
        <div className="relative">
          <div ref={body} className={cn("stream-fade overflow-hidden transition-[max-height]", long && !open ? "max-h-56" : "max-h-none")}>
            <Rendered text={text} sources={sources} q={q} />
            {state === "streaming" && <span className="caret-glow ml-0.5 inline-block h-4 w-[3px] translate-y-0.5 animate-pulse rounded-full bg-accent-500" />}
          </div>
          {long && !open && <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-white dark:from-zinc-950" />}
        </div>
      )}
      {long && state === "done" && (
        <button onClick={() => setOpen(!open)} className="mt-2 flex cursor-pointer items-center gap-1 text-sm font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
          {open ? "Weniger" : "Mehr anzeigen"} <ChevronDown className={cn("h-4 w-4 transition", open && "rotate-180")} />
        </button>
      )}

      {sources.length > 0 && (state === "done" || state === "streaming") && (
        <div className="mt-4 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
          {[...sources].filter((s) => allSources || citedNums.has(s.n) || citedNums.size === 0).sort((a, b) => Number(!citedNums.has(a.n)) - Number(!citedNums.has(b.n)) || a.n - b.n).map((s) => {
            const inner = (
              <>
                <span className="mt-px flex h-[18px] min-w-[18px] items-center justify-center rounded-md bg-zinc-100 text-[11px] font-semibold text-zinc-500 dark:bg-zinc-800">{s.n}</span>
                <span className="min-w-0">
                  <span className="line-clamp-2 text-[13px] font-medium leading-snug text-zinc-800 dark:text-zinc-200">{s.title}</span>
                  <span className="mt-1 flex items-center gap-1 text-[11.5px] text-zinc-400"><SourceIcon k={sourceKey(s.source, s.scope)} size="sm" className="h-4 w-4 rounded" />{s.outdated ? "evtl. veraltet" : s.source.replace(" (oeffentlich)", "").replace(" (intern)", "")}</span>
                </span>
              </>
            );
            const cls = cn("flex w-52 shrink-0 items-start gap-2 rounded-xl border bg-white p-2.5 text-left transition hover:border-zinc-300 hover:shadow-sm dark:bg-zinc-900/60 dark:hover:border-zinc-700",
              citedNums.has(s.n) ? "border-zinc-200/80 dark:border-zinc-800" : "border-dashed border-zinc-200 opacity-70 dark:border-zinc-800");
            if (s.mail) return <Link key={s.n} to={mailHref(s, q)} title={s.title} className={cls}>{inner}</Link>;
            if (s.scope === "telegram") return <div key={s.n} className={cls}>{inner}</div>;
            return s.external ? (
              <a key={s.n} href={s.url} target="_blank" rel="noopener noreferrer" title={s.title} className={cls}>{inner}</a>
            ) : (
              <Link key={s.n} to={docHref(s.url, q)} title={s.title} className={cls}>{inner}</Link>
            );
          })}
          {!allSources && citedNums.size > 0 && hiddenCount > 0 && (
            <button onClick={() => setAllSources(true)} className="flex shrink-0 cursor-pointer items-center rounded-xl border border-dashed border-zinc-200 px-3 text-xs text-zinc-500 hover:text-zinc-800 dark:border-zinc-800">
              + {hiddenCount} weitere
            </button>
          )}
        </div>
      )}
      {state === "done" && footer}
      {state === "done" && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-1">
            <p className="text-[11.5px] text-zinc-400">KI-generiert (Claude) · kann Fehler enthalten – wichtige Fristen bitte in der Quelle prüfen.</p>
            <FeedbackBar kind="answer" query={q} refText={text} />
          </div>
          {!deep && (
            <button onClick={() => setDeep(true)} title="Mehr Schritte, alle Quellen, OC/Moodle/Postfach durchgehen – dauert länger"
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-gradient-to-r from-accent-600 to-violet-600 px-3 py-1 text-xs font-semibold text-white shadow-sm transition hover:opacity-90">
              <Sparkles className="h-3 w-3" /> Gründlicher suchen
            </button>
          )}
          {deep && <span className="text-[11.5px] font-medium text-accent-600 dark:text-accent-300">Gründliche Suche</span>}
        </div>
      )}
      {state === "done" && text && <FollowUps q={q} first={text} firstSources={sources} />}
    </section>
  );
}
