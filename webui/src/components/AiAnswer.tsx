import { ChevronDown, RotateCw, Sparkles } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { streamAnswer, type AiSource, type AiStatus } from "../lib/api";
import { cn } from "../lib/utils";
import { docHref } from "./Results";
import { SourceIcon, sourceKey } from "./SourceIcon";
import { Link } from "./ui/link";

/** Mini-Markdown fuer KI-Antworten: **fett**, Stichpunkte "- ", Belege [n] als Nummern-Chips. */
function Inline({ text, sources, q }: { text: string; sources: AiSource[]; q: string }) {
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
  const blocks: { type: "p" | "ul"; lines: string[] }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const li = line.match(/^[-•*]\s+(.*)/);
    if (li) {
      const last = blocks[blocks.length - 1];
      if (last?.type === "ul") last.lines.push(li[1]);
      else blocks.push({ type: "ul", lines: [li[1]] });
    } else blocks.push({ type: "p", lines: [line] });
  }
  return (
    <div className="space-y-3 text-[15.5px] leading-[1.7] text-zinc-700 dark:text-zinc-300">
      {blocks.map((b, i) =>
        b.type === "p" ? (
          <p key={i}><Inline text={b.lines[0]} sources={sources} q={q} /></p>
        ) : (
          <ul key={i} className="space-y-1.5">
            {b.lines.map((l, j) => (
              <li key={j} className="flex gap-2.5">
                <span className="mt-[11px] h-1 w-1 shrink-0 rounded-full bg-zinc-400" />
                <span><Inline text={l} sources={sources} q={q} /></span>
              </li>
            ))}
          </ul>
        ),
      )}
    </div>
  );
}

export function AiAnswer({ q, ai, onCited }: { q: string; ai: AiStatus; onCited: (urls: string[]) => void }) {
  const [sources, setSources] = useState<AiSource[]>([]);
  const [text, setText] = useState("");
  const [state, setState] = useState<"idle" | "loading" | "searching" | "streaming" | "done" | "error" | "empty">("idle");
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(true);
  const [run, setRun] = useState(0);
  const body = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ai.available || !ai.enabled) return;
    const ac = new AbortController();
    setSources([]); setText(""); setErr(""); setState("loading"); setOpen(true);
    streamAnswer(q, {
      sources: setSources,
      source: (src) => setSources((x) => [...x, src]),
      searching: () => setState("searching"),
      delta: (t) => { setState("streaming"); setText((x) => x + t); },
      done: (d) => setState(d.empty ? "empty" : "done"),
      fail: (m) => { setErr(m); setState("error"); },
    }, ac.signal);
    return () => ac.abort();
  }, [q, ai.available, ai.enabled, run]);

  useEffect(() => {   // zitierte Quellen in Zitier-Reihenfolge -> Trefferliste sortiert sie nach oben
    if (state !== "done") return;
    const nums = [...text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1]));
    const urls = [...new Set(nums)].map((n) => sources.find((x) => x.n === n)?.url).filter(Boolean) as string[];
    onCited(urls);
  }, [state]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!ai.available || !ai.enabled) return null;
  if (state === "empty") return null;

  const long = text.length > 700;
  const citedNums = new Set([...text.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])));
  return (
    <section className="mb-7 animate-fade-in">
      <div className="mb-3 flex items-center gap-2">
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-accent-500 to-violet-500 text-white shadow-sm"><Sparkles className="h-3.5 w-3.5" /></span>
        <h2 className="text-[15px] font-semibold">KI-Antwort</h2>
        {(state === "loading" || state === "searching" || state === "streaming") && (
          <span className="text-xs text-zinc-400">{state === "loading" ? `liest ${sources.length || ""} Quellen …` : state === "searching" ? "sucht zusätzlich auf LMU-Seiten …" : "schreibt …"}</span>
        )}
      </div>

      {(state === "loading" || state === "searching") && (
        <div className="space-y-2.5">
          <div className="skeleton h-4 w-[92%]" /><div className="skeleton h-4 w-[85%]" /><div className="skeleton h-4 w-[60%]" />
        </div>
      )}
      {state === "error" && (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-zinc-50 px-4 py-3 text-sm text-zinc-500 dark:bg-zinc-900">
          <span>{err}</span>
          <button onClick={() => setRun((r) => r + 1)} className="flex shrink-0 cursor-pointer items-center gap-1 font-medium text-accent-700 hover:underline dark:text-accent-300"><RotateCw className="h-3.5 w-3.5" /> Nochmal</button>
        </div>
      )}
      {text && (
        <div className="relative">
          <div ref={body} className={cn("overflow-hidden transition-[max-height]", long && !open ? "max-h-56" : "max-h-none")}>
            <Rendered text={text} sources={sources} q={q} />
            {state === "streaming" && <span className="ml-0.5 inline-block h-4 w-[3px] translate-y-0.5 animate-pulse rounded-full bg-accent-500" />}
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
          {[...sources].sort((a, b) => Number(!citedNums.has(a.n)) - Number(!citedNums.has(b.n)) || a.n - b.n).map((s) => {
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
            return s.external ? (
              <a key={s.n} href={s.url} target="_blank" rel="noopener noreferrer" title={s.title} className={cls}>{inner}</a>
            ) : (
              <Link key={s.n} to={docHref(s.url, q)} title={s.title} className={cls}>{inner}</Link>
            );
          })}
        </div>
      )}
      {state === "done" && (
        <p className="mt-3 text-[11.5px] text-zinc-400">KI-generiert (Claude) aus den Quellen · kann Fehler enthalten – wichtige Fristen bitte in der Quelle prüfen.</p>
      )}
    </section>
  );
}
