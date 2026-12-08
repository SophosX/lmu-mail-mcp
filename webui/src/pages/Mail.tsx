import { ArrowLeft, Download, Lock } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Header } from "../components/Header";
import { Highlight } from "../components/Highlight";
import { Button } from "../components/ui/button";
import { api, ApiError, type MailMessage, type Me } from "../lib/api";
import { useLocation } from "../lib/router";
import { fmtDate, queryTerms } from "../lib/utils";

export function MailPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const { params } = useLocation();
  const folder = params.get("folder") || "INBOX";
  const uid = Number(params.get("uid"));
  const terms = useMemo(() => queryTerms(params.get("q") || ""), [params]);
  const [m, setM] = useState<MailMessage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.mail(folder, uid).then(setM).catch((e) => setErr(e instanceof ApiError ? e.message : "Mail konnte nicht geladen werden."));
  }, [folder, uid]);
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-3xl px-5 pb-24 pt-6">
        <Button variant="ghost" size="sm" onClick={() => history.back()} className="-ml-3 mb-4"><ArrowLeft className="h-4 w-4" /> Zurück</Button>
        {err && <div className="rounded-2xl bg-rose-50 p-5 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
        {!m && !err && <div className="space-y-3"><div className="skeleton h-8 w-3/4" /><div className="skeleton h-4 w-1/2" /><div className="skeleton mt-6 h-40" /></div>}
        {m && (
          <article className="animate-fade-in">
            <div className="mb-3 flex items-center gap-1.5 text-xs text-zinc-400"><Lock className="h-3 w-3" /> Deine Mail · {m.folder} · nur für dich sichtbar</div>
            <h1 className="text-[26px] font-semibold leading-tight tracking-tight">{m.subject || "(ohne Betreff)"}</h1>
            <div className="mt-4 space-y-0.5 text-sm text-zinc-500">
              <div><span className="text-zinc-400">Von</span> <span className="text-zinc-800 dark:text-zinc-200">{m.from}</span></div>
              <div className="truncate"><span className="text-zinc-400">An</span> {m.to}</div>
              <div><span className="text-zinc-400">Am</span> {fmtDate(m.date, true)}</div>
            </div>
            {m.attachments?.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2">
                {m.attachments.map((a, i) => (
                  <a key={i} href={api.attachmentUrl(m.folder || folder, m.uid || uid, i)} title="Herunterladen"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition hover:bg-zinc-50 dark:border-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-900">
                    <Download className="h-3.5 w-3.5" />{a.filename}{a.size_kb ? <span className="text-zinc-400">{Math.round(a.size_kb)} KB</span> : null}
                  </a>
                ))}
              </div>
            )}
            <div className="mt-6 whitespace-pre-line break-words border-t border-zinc-100 pt-6 text-[15.5px] leading-relaxed text-zinc-700 dark:border-zinc-900 dark:text-zinc-300">
              <Highlight text={m.body} terms={terms} />
            </div>
          </article>
        )}
      </main>
    </div>
  );
}
