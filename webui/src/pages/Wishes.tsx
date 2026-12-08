import { ChevronUp, Lightbulb, Loader2, MessageSquareText, Plus, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { Header } from "../components/Header";
import { Badge } from "../components/ui/badge";
import { Card } from "../components/ui/card";
import { api, type FeatureRequest, type Me } from "../lib/api";
import { cn } from "../lib/utils";

const STATUS_TONE: Record<string, "neutral" | "green" | "amber" | "red" | "accent"> = {
  offen: "neutral", geplant: "accent", "in Arbeit": "amber", erledigt: "green", abgelehnt: "red",
};

/** Feedback & Feature-Wuensche: Ideen einreichen, fuer andere abstimmen - anonym (ohne Namen). */
export function WishesPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [list, setList] = useState<FeatureRequest[] | null>(null);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [fb, setFb] = useState("");
  const [fbSent, setFbSent] = useState(false);

  const load = () => api.requests().then((r) => setList(r.requests)).catch(() => setList([]));
  useEffect(() => { load(); }, []);

  async function submit() {
    if (title.trim().length < 5) { setMsg("Bitte einen kurzen Titel (mind. 5 Zeichen)."); return; }
    setBusy(true); setMsg("");
    try {
      await api.addRequest(title.trim(), body.trim());
      setTitle(""); setBody(""); setMsg("Danke! Dein Wunsch ist eingetragen.");
      load();
    } catch (e) { setMsg(e instanceof Error ? e.message : "Fehler"); }
    setBusy(false);
  }
  async function vote(r: FeatureRequest) {
    setList((l) => l?.map((x) => x.id === r.id ? { ...x, voted: x.voted ? 0 : 1, votes: x.votes + (x.voted ? -1 : 1) } : x) ?? null);
    try { await api.vote(r.id); } catch { load(); }
  }
  async function sendFeedback() {
    if (!fb.trim()) return;
    try { await api.feedback({ kind: "allgemein", query: "", rating: 0, comment: fb.trim() }); } catch { /* still */ }
    setFb(""); setFbSent(true);
  }

  const input = "w-full rounded-xl border border-zinc-200 bg-white px-3.5 py-2.5 text-sm outline-none transition focus:border-accent-400 focus:ring-4 focus:ring-accent-500/10 dark:border-zinc-700 dark:bg-zinc-900";
  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-3xl px-5 pb-24 pt-10">
        <h1 className="text-3xl font-semibold tracking-tight">Feedback & Wünsche</h1>
        <p className="mt-2 text-zinc-500">Was fehlt dir, was nervt, was wäre richtig gut? Wünsche einreichen und für die Ideen anderer abstimmen – die meistgewünschten kommen zuerst dran. Alles anonym, ohne Namen.</p>

        <Card className="mt-8 p-5">
          <div className="mb-3 flex items-center gap-2 font-semibold"><Lightbulb className="h-4 w-4 text-amber-500" /> Neuer Wunsch</div>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={140} placeholder="z. B. Altklausuren nach Fach sortiert anzeigen" className={input} />
          <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} maxLength={3000} placeholder="Details (optional): Wofür brauchst du es, wie stellst du es dir vor?" className={cn(input, "mt-2 resize-y")} />
          <div className="mt-3 flex items-center gap-3">
            <button onClick={submit} disabled={busy} className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-accent-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-accent-700 disabled:opacity-50">
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Wunsch einreichen
            </button>
            {msg && <span className="text-sm text-zinc-500">{msg}</span>}
          </div>
        </Card>

        <h2 className="mt-10 text-lg font-semibold">Alle Wünsche</h2>
        {!list ? <div className="mt-6 flex justify-center"><Loader2 className="h-5 w-5 animate-spin text-zinc-300" /></div>
          : list.length === 0 ? <p className="mt-3 text-sm text-zinc-500">Noch keine Wünsche – sei die/der Erste!</p>
            : (
              <ul className="mt-3 space-y-2.5">
                {list.map((r) => (
                  <li key={r.id}>
                    <Card className="flex gap-4 p-4">
                      <button onClick={() => vote(r)} title={r.voted ? "Stimme zurücknehmen" : "Will ich auch!"}
                        className={cn("flex w-12 shrink-0 cursor-pointer flex-col items-center justify-center rounded-xl border py-1.5 transition",
                          r.voted ? "border-accent-300 bg-accent-50 text-accent-700 dark:border-accent-500/40 dark:bg-accent-500/10 dark:text-accent-200"
                            : "border-zinc-200 text-zinc-500 hover:border-accent-300 hover:text-accent-700 dark:border-zinc-700")}>
                        <ChevronUp className="h-4 w-4" />
                        <span className="text-sm font-semibold tabular-nums">{r.votes}</span>
                      </button>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{r.title}</span>
                          <Badge tone={STATUS_TONE[r.status] || "neutral"}>{r.status}</Badge>
                          {r.mine ? <span className="text-xs text-zinc-400">von dir</span> : null}
                        </div>
                        {r.body && <p className="mt-1 whitespace-pre-line text-sm text-zinc-600 dark:text-zinc-400">{r.body}</p>}
                        {r.answer && (
                          <p className="mt-2 flex gap-2 rounded-lg bg-zinc-50 px-3 py-2 text-sm text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-300">
                            <MessageSquareText className="mt-0.5 h-4 w-4 shrink-0 text-accent-500" /> {r.answer}
                          </p>
                        )}
                      </div>
                    </Card>
                  </li>
                ))}
              </ul>
            )}

        <Card className="mt-10 p-5">
          <div className="mb-1 font-semibold">Allgemeines Feedback</div>
          <p className="mb-3 text-sm text-zinc-500">Lob, Kritik, ein Fehler, eine falsche Frist? Schreib es hier – geht anonym direkt an den Betreiber.</p>
          {fbSent ? <p className="text-sm text-emerald-600 dark:text-emerald-400">Danke, ist angekommen!</p> : (
            <div className="flex items-end gap-2">
              <textarea value={fb} onChange={(e) => setFb(e.target.value)} rows={3} maxLength={2000} placeholder="Dein Feedback …" className={cn(input, "resize-y")} />
              <button onClick={sendFeedback} disabled={!fb.trim()} className="inline-flex h-10 cursor-pointer items-center gap-1.5 rounded-xl bg-accent-600 px-3.5 text-sm font-semibold text-white transition hover:bg-accent-700 disabled:opacity-40">
                <Send className="h-4 w-4" /> Senden
              </button>
            </div>
          )}
        </Card>
      </main>
    </div>
  );
}
