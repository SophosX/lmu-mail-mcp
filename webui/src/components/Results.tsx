import { AlertTriangle, ArrowUpRight, Check, ChevronDown, Download, FileText, Paperclip, Sparkles } from "lucide-react";
import { useState } from "react";
import { api, type Altfrage, type MailHit, type TgHit, type WissenHit } from "../lib/api";
import { cn, fmtAgo, fmtDate, hostOf } from "../lib/utils";
import { Highlight } from "./Highlight";
import { COLLECTIONS, SourceIcon, sourceKey } from "./SourceIcon";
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

export function LiveBadge({ hit }: { hit: { live_check?: string; last_checked?: string | null } }) {
  const lc = hit.live_check || "";
  if (lc.startsWith("Quelle gerade nicht"))
    return <span className="text-amber-600 dark:text-amber-400">Quelle offline · Stand {fmtAgo(hit.last_checked)}</span>;
  if (lc) return <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400"><Check className="h-3 w-3" />live geprüft</span>;
  return null;
}

function parts(h: WissenHit) {
  const k = sourceKey(h.source, h.scope, h.collection);
  const segs = h.title.split(" › ");
  const title = (h.display_title || h.title).split(" › ").pop() || h.title;
  const where = k === "moodle" ? segs.slice(0, -1).join(" › ") || "Moodle" : COLLECTIONS[h.collection] || hostOf(h.url);
  return { k, title, where };
}

export function HitItem({ h, terms, q, cited }: { h: WissenHit; terms: string[]; q: string; cited?: number }) {
  const { k, title, where } = parts(h);
  const date = meaningfulDate(h);
  return (
    <article className="group relative -mx-3 flex animate-fade-in gap-3.5 rounded-2xl px-3 py-3.5 transition-colors hover:bg-zinc-50 dark:hover:bg-zinc-900/50">
      <SourceIcon k={k} className="mt-0.5" />
      <div className="min-w-0 flex-1">
        <Link to={docHref(h.url, q, terms)} className="block text-[16px] font-semibold leading-snug text-zinc-900 after:absolute after:inset-0 group-hover:text-accent-700 dark:text-zinc-100 dark:group-hover:text-accent-300">
          {title}
        </Link>
        <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-1.5 text-[12.5px] text-zinc-400">
          <span className="truncate">{where}</span>
          {h.type === "pdf" && <><span>·</span><span className="inline-flex items-center gap-0.5"><FileText className="h-3 w-3" />PDF</span></>}
          {date && <><span>·</span><span>{fmtDate(date)}</span></>}
          {k === "moodle" && <><span>·</span><span>{h.shared ? "offener Kurs (geteilt)" : "dein Kurs"}</span></>}
          {(h.live_check || h.last_checked) && <><span>·</span><LiveBadge hit={h} /></>}
          {cited !== undefined && <><span>·</span><span className="inline-flex items-center gap-1 font-medium text-accent-600 dark:text-accent-300"><Sparkles className="h-3 w-3" />in der KI-Antwort</span></>}
        </div>
        {h.possibly_outdated && (
          <div className="mt-1 inline-flex items-center gap-1 text-[12.5px] text-amber-600 dark:text-amber-400"><AlertTriangle className="h-3 w-3" />Möglicherweise veraltet: {h.possibly_outdated}</div>
        )}
        <p className="hl-strong mt-1 line-clamp-2 text-[14px] leading-relaxed text-zinc-500 dark:text-zinc-400">
          <Highlight text={(h.snippet || "").replace(/^…\s*/, "")} terms={terms} />
        </p>
      </div>
      {h.downloadable && (
        <a href={api.fileUrl(h.url)} title="Herunterladen" onClick={(e) => e.stopPropagation()}
          className="relative z-10 mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-zinc-200 bg-white text-zinc-500 transition hover:border-zinc-300 hover:text-zinc-900 hover:shadow-sm dark:border-zinc-800 dark:bg-zinc-900 dark:hover:text-zinc-100">
          <Download className="h-4 w-4" />
        </a>
      )}
    </article>
  );
}

export function AltfrageCard({ a, terms }: { a: Altfrage; terms: string[] }) {
  const [show, setShow] = useState(false);
  const correct = new Set((Array.isArray(a.correct) ? a.correct : a.correct ? [a.correct] : []).map((c) => String(c).trim().toUpperCase()));
  return (
    <article className="animate-fade-in rounded-2xl border border-zinc-200/80 p-4 dark:border-zinc-800">
      <div className="mb-1.5 text-xs text-zinc-400">{[a.subject, a.topic !== "Ohne Thema" ? a.topic : null, a.exam].filter(Boolean).join(" · ")}</div>
      <p className="hl-strong text-[14.5px] font-medium leading-relaxed"><Highlight text={a.question.replace(/\s*\[[^\]]+\]\s*$/, "")} terms={terms} /></p>
      {show && (
        <ol className="mt-3 space-y-1">
          {a.options.map((o, i) => {
            const text = o.replace(/\s*<-\s*richtig\s*$/i, "");
            const ok = correct.has(text.match(/^([A-H])[).]/)?.[1] ?? "");
            return (
              <li key={i} className={cn("flex gap-2 rounded-lg px-3 py-1.5 text-sm", ok ? "bg-emerald-50 font-medium text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300" : "text-zinc-600 dark:text-zinc-400")}>
                <span className="flex-1">{text}</span>{ok && <Check className="h-4 w-4 shrink-0" />}
              </li>
            );
          })}
        </ol>
      )}
      <button onClick={() => setShow(!show)} className="mt-2 inline-flex cursor-pointer items-center gap-1 text-sm font-medium text-accent-700 hover:underline dark:text-accent-300">
        {show ? "Ausblenden" : "Antworten & Lösung"} <ChevronDown className={cn("h-4 w-4 transition-transform", show && "rotate-180")} />
      </button>
    </article>
  );
}

export function TelegramItem({ m, terms }: { m: TgHit; terms: string[] }) {
  return (
    <div className="animate-fade-in py-2.5">
      <div className="flex items-baseline gap-2 text-[12.5px]">
        <span className="truncate font-medium text-zinc-700 dark:text-zinc-300">{m.chat}</span>
        <span className="ml-auto shrink-0 text-zinc-400">{fmtDate(m.date)}</span>
      </div>
      <p className="hl-strong mt-0.5 line-clamp-3 text-[13.5px] leading-snug text-zinc-500 dark:text-zinc-400">
        {m.from && <span className="text-zinc-600 dark:text-zinc-300">{m.from}: </span>}
        <Highlight text={m.text || (m.media ? `[${m.media}]` : "")} terms={terms} />
      </p>
    </div>
  );
}

export function MailItem({ m, q }: { m: MailHit; q: string }) {
  const from = m.from.replace(/\s*<[^>]+>$/, "").replace(/^"|"$/g, "") || m.from;
  return (
    <Link to={`/mail?${new URLSearchParams({ folder: m.folder || "INBOX", uid: String(m.uid), q })}`}
      className="group -mx-2 block animate-fade-in rounded-xl px-2 py-2 transition hover:bg-zinc-50 dark:hover:bg-zinc-900/60">
      <div className="flex items-baseline gap-2 text-[12.5px]">
        <span className={cn("truncate", m.unread ? "font-semibold text-zinc-800 dark:text-zinc-100" : "font-medium text-zinc-700 dark:text-zinc-300")}>{from}</span>
        <span className="ml-auto shrink-0 text-zinc-400">{fmtDate(m.date)}</span>
      </div>
      <div className="mt-0.5 flex items-center gap-1 text-[13.5px] text-zinc-500 group-hover:text-zinc-800 dark:text-zinc-400 dark:group-hover:text-zinc-200">
        {m.probably_has_attachments && <Paperclip className="h-3 w-3 shrink-0" />}
        <span className="truncate">{m.subject || "(ohne Betreff)"}</span>
        <ArrowUpRight className="ml-auto h-3.5 w-3.5 shrink-0 opacity-0 transition group-hover:opacity-60" />
      </div>
    </Link>
  );
}

export function SkeletonResults() {
  return (
    <div className="space-y-6 py-2">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="flex gap-3.5">
          <div className="skeleton h-8 w-8 rounded-lg" />
          <div className="flex-1 space-y-2"><div className="skeleton h-4 w-2/3" /><div className="skeleton h-3 w-1/3" /><div className="skeleton h-3 w-full" /></div>
        </div>
      ))}
    </div>
  );
}
