import { ArrowLeft, ArrowUpRight, ChevronsDown, Download, FileText } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Header } from "../components/Header";
import { Highlight } from "../components/Highlight";
import { LiveBadge, meaningfulDate } from "../components/Results";
import { COLLECTIONS, SourceIcon, sourceKey } from "../components/SourceIcon";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { api, ApiError, type DocResult, type Me } from "../lib/api";
import { useLocation } from "../lib/router";
import { escapeRegExp, fmtDate, hostOf, queryTerms } from "../lib/utils";

export function DocumentPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const { params } = useLocation();
  const url = params.get("url") || "";
  const q = params.get("q") || "";
  const t = params.get("t");
  const terms = useMemo(() => (t ? t.split("|").filter(Boolean) : queryTerms(q)), [t, q]);
  const [doc, setDoc] = useState<DocResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const body = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setDoc(null); setErr(null);
    api.doc(url).then((d) => { setDoc(d); document.title = `${d.title} – studi.`; })
      .catch((e) => setErr(e instanceof ApiError ? e.message : "Dokument konnte nicht geladen werden."));
  }, [url]);

  const jump = () => {
    const marks = Array.from(body.current?.querySelectorAll("mark") ?? []);
    const cur = marks.findIndex((m) => m.getBoundingClientRect().top > 140);
    (marks[cur >= 0 ? cur : 0] as HTMLElement | undefined)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const paras = useMemo(() => (doc?.text ?? "").split(/\n{2,}|\n(?=[-•*] )/).map((p) => p.trim()).filter(Boolean), [doc]);
  const k = doc ? sourceKey(doc.scope, doc.scope) : "web";
  const hits = terms.length && doc?.text ? (doc.text.match(new RegExp(`(${terms.map(escapeRegExp).join("|")})`, "giu")) || []).length : 0;
  const openUrl = doc ? doc.url.replace("/webservice/pluginfile.php", "/pluginfile.php") : "";
  const downloadable = !!doc && (doc.type === "pdf" || /pluginfile\.php|drive\.google\.com\/file|docs\.google\.com|\.(pdf|docx?|pptx?|xlsx?|zip)(\?|$)/i.test(doc.url));
  const date = doc ? meaningfulDate({ type: doc.type, document_date: doc.document_date, last_checked: doc.as_of }) : null;

  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-3xl px-5 pb-24 pt-6">
        <Button variant="ghost" size="sm" onClick={() => history.length > 1 ? history.back() : (location.href = "/")} className="-ml-3 mb-4">
          <ArrowLeft className="h-4 w-4" /> Zurück
        </Button>
        {err && <div className="rounded-2xl bg-rose-50 p-5 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
        {!doc && !err && (
          <div className="space-y-4">
            <div className="skeleton h-4 w-48" /><div className="skeleton h-9 w-4/5" /><div className="skeleton mt-6 h-4 w-full" />
            {Array.from({ length: 8 }).map((_, i) => <div key={i} className="skeleton h-4" style={{ width: `${70 + ((i * 37) % 30)}%` }} />)}
            <p className="pt-2 text-sm text-zinc-400">Wird gerade live bei der Quelle abgerufen …</p>
          </div>
        )}
        {doc && (
          <article className="animate-fade-in">
            <div className="mb-3 flex items-center gap-2.5 text-sm text-zinc-500">
              <SourceIcon k={k} size="sm" />
              <span className="font-medium text-zinc-700 dark:text-zinc-300">{COLLECTIONS[doc.collection] || (k === "moodle" ? "Moodle" : doc.collection)}</span>
              <span className="truncate text-zinc-400">{hostOf(doc.url)}</span>
            </div>
            <h1 className="text-balance text-[28px] font-semibold leading-tight tracking-tight sm:text-[32px]">{doc.title}</h1>
            <div className="mt-4 flex flex-wrap items-center gap-1.5">
              <LiveBadge hit={{ live_check: doc.live_check, last_checked: doc.as_of }} />
              {doc.type === "pdf" && <Badge><FileText className="h-3 w-3" />PDF</Badge>}
              {date && <Badge>Dokument vom {fmtDate(date)}</Badge>}
              <span className="text-xs text-zinc-400">Stand {fmtDate(doc.as_of, true)}</span>
            </div>
            <div className="mt-5 flex flex-wrap gap-2">
              {downloadable && (
                <a href={api.fileUrl(doc.url)}
                  className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-zinc-900 px-3.5 text-sm font-medium text-white hover:bg-zinc-700 dark:bg-white dark:text-zinc-900 dark:hover:bg-zinc-200">
                  <Download className="h-4 w-4" /> Herunterladen
                </a>
              )}
              <a href={openUrl} target="_blank" rel="noopener noreferrer"
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-zinc-200 px-3.5 text-sm font-medium hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900">
                {k === "moodle" ? "In Moodle öffnen" : k === "oc" ? "Im OC öffnen" : /google\.com/.test(doc.url) ? "In Google Drive öffnen" : "Original öffnen"} <ArrowUpRight className="h-4 w-4" />
              </a>
              {hits > 0 && (
                <Button variant="secondary" size="sm" className="h-9" onClick={jump}>
                  <ChevronsDown className="h-4 w-4" /> Zur Fundstelle <span className="text-zinc-400">({hits})</span>
                </Button>
              )}
            </div>
            <div ref={body} className="mt-8 space-y-4 border-t border-zinc-100 pt-8 text-[16px] leading-[1.75] text-zinc-700 dark:border-zinc-900 dark:text-zinc-300">
              {paras.map((p, i) => (
                <p key={i} className="whitespace-pre-line break-words"><Highlight text={p} terms={terms} /></p>
              ))}
              {doc.text_truncated && <p className="text-sm italic text-zinc-400">… gekürzt – vollständig im Original.</p>}
            </div>
          </article>
        )}
      </main>
    </div>
  );
}
