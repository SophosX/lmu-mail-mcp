import { BookOpenCheck, CalendarPlus, Download, ExternalLink, Eye, FileArchive, FileText, Layers, ListChecks, Loader2, Plug, ScrollText, Search } from "lucide-react";
import { useState } from "react";
import type { AiAction, AiActions, TimelineItem } from "../lib/api";
import { api } from "../lib/api";
import { downloadIcs } from "../lib/ics";
import { navigate } from "../lib/router";
import { docHref } from "./Results";

const ICON = { lsf_bericht: Download, ansehen: Eye, herunterladen: Download, lernen: Layers, quiz: ListChecks, zusammenfassen: FileText, altfragen: ScrollText, oeffnen: ExternalLink, quellen: Plug };
const DEFAULT_LABEL = { lsf_bericht: "PDF herunterladen", ansehen: "Ansehen", herunterladen: "Herunterladen", lernen: "Lernkarten", quiz: "Quiz", zusammenfassen: "Zusammenfassen", altfragen: "Altfragen üben", oeffnen: "Öffnen", quellen: "Quellen verbinden" };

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

/** Offizieller LSF-Bericht als PDF: dauert einige Sekunden (VPN + Anmeldung) -> eigener Ladezustand. */
export function LsfReportButton({ report, label, className }: { report: string; label?: string; className: string }) {
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  const [msg, setMsg] = useState("");
  async function load() {
    if (state === "busy") return;
    setState("busy");
    try {
      const r = await fetch(api.lsfReportUrl(report), { credentials: "same-origin" });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        throw new Error(j.error || `Fehler ${r.status}`);
      }
      const blob = await r.blob();
      const cd = r.headers.get("content-disposition") || "";
      const m = /filename\*=UTF-8''([^;]+)/.exec(cd);
      const name = m ? decodeURIComponent(m[1]) : `LSF ${report}.pdf`;
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 30000);
      setState("idle");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Fehler"); setState("error");
    }
  }
  return (
    <span className="inline-flex flex-col">
      <button onClick={load} className={className} title={`${report} – offizielles PDF aus dem LSF`} disabled={state === "busy"}>
        {state === "busy" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
        {state === "busy" ? "Wird aus dem LSF geholt …" : (label || "PDF herunterladen")}
      </button>
      {state === "error" && <span className="mt-1 max-w-xs text-xs text-rose-600 dark:text-rose-400">{msg}</span>}
    </span>
  );
}

/** Naechste Schritte unter der KI-Antwort: KI-Vorschlaege + feste Aktionen (Kalender, alle Dateien). */
export function ActionBar({ acts, q, timeline, files, aiOn }: { acts: AiActions | null; q: string; timeline: TimelineItem[]; files: { url: string; title: string }[]; aiOn: boolean }) {
  const actions = (acts?.actions ?? []).filter((a, i, arr) => arr.findIndex((b) => b.type === a.type && b.url === a.url && b.report === a.report) === i);
  const next = timeline[0];
  const btn = "inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3.5 py-1.5 text-[13px] font-medium text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:border-accent-500/40 dark:hover:bg-accent-500/10 dark:hover:text-accent-200";
  if (!actions.length && !next && files.length < 2 && !(acts?.followups?.length)) return null;
  return (
    <div className="mt-4 space-y-3">
      <div className="flex flex-wrap gap-2">
        {actions.map((a, i) => {
          if (a.type === "lsf_bericht") return <LsfReportButton key={i} report={a.report || "Leistungsübersicht"} label={a.label} className={btn} />;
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
