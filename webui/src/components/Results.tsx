import { ArrowUpRight, Check, CheckCircle2, ChevronDown, FileText, Paperclip, Quote, RefreshCw, Share2, WifiOff } from "lucide-react";
import { useState } from "react";
import type { Altfrage, BestPassage, MailHit, TgHit, WissenHit } from "../lib/api";
import { cn, fmtAgo, fmtDate, hostOf } from "../lib/utils";
import { Highlight } from "./Highlight";
import { COLLECTIONS, SourceIcon, sourceKey } from "./SourceIcon";
import { Badge } from "./ui/badge";
import { Link } from "./ui/link";

export function docHref(url: string, q: string, terms?: string[]) {
  const p: Record<string, string> = { url, q };
  if (terms?.length) p.t = terms.join("|");
  return `/dokument?${new URLSearchParams(p)}`;
}

/** Webserver melden bei dynamischen Seiten oft "heute" als Aenderungsdatum - dann nicht anzeigen. */
export function meaningfulDate(h: { type: string; document_date: string | null; last_checked?: string | null }) {
  if (!h.document_date) return null;
  if (h.type === "pdf") return h.document_date;
  const d = h.document_date.slice(0, 10);
  const today = new Date().toISOString().slice(0, 10);
  if (d === today || (h.last_checked && d === h.last_checked.slice(0, 10))) return null;
  return h.document_date;
}

function splitTitle(h: WissenHit): { crumbs: string[]; title: string } {
  const parts = h.title.split(" › ");
  if (parts.length > 1) return { crumbs: parts.slice(0, -1), title: parts[parts.length - 1] };
  return { crumbs: [], title: h.title.replace(/\s+[-–|]\s+(LMU München|Regierung von Oberbayern|www\.impp\.de|Fachschaft Medizin.*)$/i, "") };
}

export function LiveBadge({ hit }: { hit: { live_check?: string; last_checked?: string | null } }) {
  const lc = hit.live_check || "";
  if (lc.startsWith("unveraendert") || lc.startsWith("jetzt live geprueft"))
    return <Badge tone="green" title={`Gerade bei der Quelle geprüft (${hit.last_checked ?? ""})`}><CheckCircle2 className="h-3 w-3" />live geprüft</Badge>;
  if (lc.startsWith("geaendert") || lc.startsWith("jetzt live geholt"))
    return <Badge tone="accent" title="Die Quelle hat sich geändert – Ausschnitt ist neu"><RefreshCw className="h-3 w-3" />gerade aktualisiert</Badge>;
  if (lc.startsWith("Quelle gerade nicht"))
    return <Badge tone="amber" title={lc}><WifiOff className="h-3 w-3" />Quelle offline · Stand {fmtAgo(hit.last_checked)}</Badge>;
  if (hit.last_checked) return <Badge title={`Zuletzt abgerufen ${hit.last_checked}`}>Stand {fmtAgo(hit.last_checked)}</Badge>;
  return null;
}

export function HitCard({ h, terms, q }: { h: WissenHit; terms: string[]; q: string }) {
  const date = meaningfulDate(h);
  const k = sourceKey(h.source, h.scope);
  const { crumbs, title } = splitTitle(h);
  const label = k === "web" || k === "oc" ? COLLECTIONS[h.collection] || h.collection : crumbs.shift() || "Moodle";
  return (
    <article className="group animate-fade-in py-5">
      <div className="mb-1.5 flex min-w-0 items-center gap-2.5 text-[13px]">
        <SourceIcon k={k} size="sm" />
        <div className="min-w-0 leading-tight">
          <div className="truncate font-medium text-zinc-700 dark:text-zinc-300">{label}</div>
          <div className="truncate text-zinc-400">{[hostOf(h.url), ...crumbs].join(" › ")}</div>
        </div>
      </div>
      <Link to={docHref(h.url, q, terms)}
        className="text-[19px] font-medium leading-snug text-accent-700 decoration-accent-300 underline-offset-[3px] hover:underline dark:text-accent-300">
        {title}
      </Link>
      <p className="mt-1.5 line-clamp-3 text-[15px] leading-relaxed text-zinc-600 dark:text-zinc-400">
        <Highlight text={h.snippet || ""} terms={terms} />
      </p>
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        <LiveBadge hit={h} />
        {h.type === "pdf" && <Badge><FileText className="h-3 w-3" />PDF</Badge>}
        {date && <Badge title="Datum des Dokuments">vom {fmtDate(date)}</Badge>}
        {k === "moodle" && (h.shared
          ? <Badge tone="accent" title="Offener Kurs – alle mit Med.Moodle-Zugang dürfen ihn sehen"><Share2 className="h-3 w-3" />geteilt · offener Kurs</Badge>
          : <Badge>aus deinem Kurs</Badge>)}
        {k === "oc" && <Badge>nur mit OC-Zugang</Badge>}
      </div>
    </article>
  );
}

export function BestPassageCard({ p, terms, q }: { p: BestPassage; terms: string[]; q: string }) {
  const k = sourceKey(p.source, p.source === "Moodle" ? "moodle" : p.source.startsWith("OC") ? "oc" : "web");
  const [open, setOpen] = useState(false);
  const long = p.text.length > 420;
  return (
    <section className="relative mb-2 animate-fade-in overflow-hidden rounded-2xl border border-accent-200/70 bg-gradient-to-br from-accent-50/80 via-white to-white p-5 sm:p-6 dark:border-accent-500/20 dark:from-accent-500/10 dark:via-zinc-900/60 dark:to-zinc-900/60">
      <div className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-accent-700 dark:text-accent-300">
        <Quote className="h-3.5 w-3.5" /> Bester Abschnitt
      </div>
      <p className={cn("whitespace-pre-line text-[15.5px] leading-relaxed text-zinc-800 dark:text-zinc-200", long && !open && "line-clamp-[8]")}>
        <Highlight text={p.text} terms={terms} />
      </p>
      {long && (
        <button onClick={() => setOpen(!open)} className="mt-2 inline-flex cursor-pointer items-center gap-1 text-sm font-medium text-accent-700 hover:underline dark:text-accent-300">
          {open ? "Weniger" : "Ganzen Abschnitt lesen"} <ChevronDown className={cn("h-4 w-4 transition-transform", open && "rotate-180")} />
        </button>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-accent-100 pt-3.5 dark:border-accent-500/15">
        <SourceIcon k={k} size="sm" />
        <Link to={docHref(p.url, q, terms)} className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-800 hover:text-accent-700 dark:text-zinc-200 dark:hover:text-accent-300">
          {p.title}
        </Link>
        {p.last_checked && <Badge tone="green"><CheckCircle2 className="h-3 w-3" />live geprüft</Badge>}
      </div>
    </section>
  );
}

export function AltfrageCard({ a, terms }: { a: Altfrage; terms: string[] }) {
  const [show, setShow] = useState(false);
  const correct = new Set((Array.isArray(a.correct) ? a.correct : a.correct ? [a.correct] : []).map((c) => String(c).trim().toUpperCase()));
  return (
    <article className="animate-fade-in rounded-2xl border border-zinc-200/80 p-5 dark:border-zinc-800">
      <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs">
        <Badge tone="accent">{a.subject}</Badge>
        {a.topic && a.topic !== "Ohne Thema" && <Badge>{a.topic}</Badge>}
        {a.exam && <Badge>{a.exam}</Badge>}
      </div>
      <p className="text-[15px] font-medium leading-relaxed"><Highlight text={a.question.replace(/\s*\[[^\]]+\]\s*$/, "")} terms={terms} /></p>
      <ol className="mt-3 space-y-1.5">
        {a.options.map((o, i) => {
          const text = o.replace(/\s*<-\s*richtig\s*$/i, "");
          const letter = text.match(/^([A-H])[).]/)?.[1] ?? "";
          const ok = show && correct.has(letter);
          return (
            <li key={i} className={cn("flex gap-2 rounded-lg px-3 py-2 text-sm transition-colors",
              ok ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-500/20" : "bg-zinc-50 text-zinc-700 dark:bg-zinc-800/50 dark:text-zinc-300")}>
              <span className="flex-1">{text}</span>
              {ok && <Check className="h-4 w-4 shrink-0" />}
            </li>
          );
        })}
      </ol>
      {correct.size > 0 && (
        <button onClick={() => setShow(!show)} className="mt-3 inline-flex cursor-pointer items-center gap-1 text-sm font-medium text-accent-700 hover:underline dark:text-accent-300">
          {show ? "Lösung verbergen" : "Lösung zeigen"} <ChevronDown className={cn("h-4 w-4 transition-transform", show && "rotate-180")} />
        </button>
      )}
    </article>
  );
}

export function TelegramCard({ m, terms }: { m: TgHit; terms: string[] }) {
  return (
    <article className="animate-fade-in rounded-2xl border border-zinc-200/80 p-4 dark:border-zinc-800">
      <div className="mb-1.5 flex items-center gap-2 text-[13px]">
        <SourceIcon k="telegram" size="sm" />
        <span className="truncate font-medium text-zinc-700 dark:text-zinc-300">{m.chat}</span>
        <span className="ml-auto shrink-0 text-zinc-400">{fmtDate(m.date, true)}</span>
      </div>
      {m.from && <div className="mb-0.5 text-xs font-medium text-cyan-700 dark:text-cyan-400">{m.from}</div>}
      <p className="line-clamp-5 whitespace-pre-line text-[14.5px] leading-relaxed text-zinc-700 dark:text-zinc-300">
        <Highlight text={m.text || (m.media ? `[${m.media}]` : "")} terms={terms} />
      </p>
    </article>
  );
}

export function MailRow({ m, q }: { m: MailHit; q: string }) {
  const from = m.from.replace(/\s*<[^>]+>$/, "").replace(/^"|"$/g, "") || m.from;
  return (
    <Link to={`/mail?${new URLSearchParams({ folder: m.folder || "INBOX", uid: String(m.uid), q })}`}
      className="flex animate-fade-in items-center gap-3 rounded-xl px-3 py-2.5 transition-colors hover:bg-zinc-50 dark:hover:bg-zinc-900">
      <span className={cn("h-2 w-2 shrink-0 rounded-full", m.unread ? "bg-accent-500" : "bg-transparent")} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className={cn("truncate text-sm", m.unread ? "font-semibold" : "font-medium text-zinc-700 dark:text-zinc-300")}>{from}</span>
          <span className="ml-auto shrink-0 text-xs text-zinc-400">{fmtDate(m.date)}</span>
        </div>
        <div className="flex items-center gap-1.5 truncate text-sm text-zinc-500">
          {m.probably_has_attachments && <Paperclip className="h-3.5 w-3.5 shrink-0" />}
          <span className="truncate">{m.subject || "(ohne Betreff)"}</span>
          {m.folder && m.folder !== "INBOX" && <span className="shrink-0 text-xs text-zinc-400">· {m.folder}</span>}
        </div>
      </div>
      <ArrowUpRight className="h-4 w-4 shrink-0 text-zinc-300" />
    </Link>
  );
}

export function SkeletonResults() {
  return (
    <div className="space-y-7 py-5">
      <div className="skeleton h-36 w-full rounded-2xl" />
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="space-y-2.5">
          <div className="flex items-center gap-2"><div className="skeleton h-6 w-6" /><div className="skeleton h-3 w-40" /></div>
          <div className="skeleton h-5 w-3/4" />
          <div className="skeleton h-3.5 w-full" />
          <div className="skeleton h-3.5 w-5/6" />
        </div>
      ))}
    </div>
  );
}
