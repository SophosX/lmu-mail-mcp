import { BookOpenCheck, CalendarPlus, Download, ExternalLink, Eye, FileArchive, FileText, Layers, ListChecks, Plug, ScrollText, Search } from "lucide-react";
import type { AiAction, AiActions, TimelineItem } from "../lib/api";
import { api } from "../lib/api";
import { downloadIcs } from "../lib/ics";
import { navigate } from "../lib/router";
import { docHref } from "./Results";

const ICON = { ansehen: Eye, herunterladen: Download, lernen: Layers, quiz: ListChecks, zusammenfassen: FileText, altfragen: ScrollText, oeffnen: ExternalLink, quellen: Plug };
const DEFAULT_LABEL = { ansehen: "Ansehen", herunterladen: "Herunterladen", lernen: "Lernkarten", quiz: "Quiz", zusammenfassen: "Zusammenfassen", altfragen: "Altfragen üben", oeffnen: "Öffnen", quellen: "Quellen verbinden" };

export function learnHref(url: string, mode: string) {
  return `/lernen?${new URLSearchParams({ url, mode })}`;
}

function go(a: AiAction, q: string) {
  if (a.type === "quellen") return navigate("/quellen");
  if (a.type === "altfragen") return navigate(`/?${new URLSearchParams({ q: a.topic || q, f: "altfragen" })}`);
  if (!a.url) return;
  if (a.type === "herunterladen") { location.href = api.fileUrl(a.url); return; }
  if (a.type === "oeffnen" || a.external) { window.open(a.url, "_blank", "noopener"); return; }
  if (a.type === "lernen") return navigate(learnHref(a.url, "karten"));
  if (a.type === "quiz") return navigate(learnHref(a.url, "quiz"));
  if (a.type === "zusammenfassen") return navigate(learnHref(a.url, "zusammenfassung"));
  navigate(docHref(a.url, q));
}

/** Naechste Schritte unter der KI-Antwort: KI-Vorschlaege + feste Aktionen (Kalender, alle Dateien). */
export function ActionBar({ acts, q, timeline, files, aiOn }: { acts: AiActions | null; q: string; timeline: TimelineItem[]; files: { url: string; title: string }[]; aiOn: boolean }) {
  const actions = (acts?.actions ?? []).filter((a, i, arr) => arr.findIndex((b) => b.type === a.type && b.url === a.url) === i);
  const next = timeline[0];
  const btn = "inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3.5 py-1.5 text-[13px] font-medium text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:border-accent-500/40 dark:hover:bg-accent-500/10 dark:hover:text-accent-200";
  if (!actions.length && !next && files.length < 2 && !(acts?.followups?.length)) return null;
  return (
    <div className="mt-4 space-y-3">
      <div className="flex flex-wrap gap-2">
        {actions.map((a, i) => {
          const Icon = ICON[a.type] || BookOpenCheck;
          return (
            <button key={i} onClick={() => go(a, q)} className={btn} title={a.title}>
              <Icon className="h-3.5 w-3.5" /> {a.label || DEFAULT_LABEL[a.type]}
            </button>
          );
        })}
        {next && (
          <button className={btn} onClick={() => downloadIcs(next.date, next.text.slice(0, 90), next.text, next.url)} title="Als Kalendertermin speichern (.ics)">
            <CalendarPlus className="h-3.5 w-3.5" /> Nächsten Termin in Kalender
          </button>
        )}
        {files.length >= 2 && (
          <a className={btn} href={api.zipUrl(files.map((f) => f.url))} title={files.map((f) => f.title).join("\n")}>
            <FileArchive className="h-3.5 w-3.5" /> Alle {files.length} Dateien (ZIP)
          </a>
        )}
      </div>
      {aiOn && (acts?.followups?.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[13px]">
          <span className="text-zinc-400">Weiterfragen:</span>
          {acts!.followups.map((f, i) => (
            <button key={i} onClick={() => navigate(`/?${new URLSearchParams({ q: f })}`)}
              className="inline-flex cursor-pointer items-center gap-1 text-accent-700 hover:underline dark:text-accent-300">
              <Search className="h-3 w-3" /> {f}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
