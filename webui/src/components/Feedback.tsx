import { Check, MessageSquarePlus, Send, ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { cn } from "../lib/utils";

/** 👍/👎 + optionaler Kommentar - anonym (ohne Mailadresse) gespeichert, hilft beim Verbessern. */
export function FeedbackBar({ kind, query, refText }: { kind: "answer" | "search" | "overview"; query: string; refText?: string }) {
  const [rating, setRating] = useState<0 | 1 | -1>(0);
  const [open, setOpen] = useState(false);
  const [comment, setComment] = useState("");
  const [sent, setSent] = useState(false);

  async function send(r: 0 | 1 | -1, c = "") {
    try { await api.feedback({ kind, query, rating: r, comment: c, ref: (refText || "").slice(0, 400) }); } catch { /* still */ }
  }
  function rate(r: 1 | -1) {
    if (rating) return;
    setRating(r);
    send(r);
    if (r === -1) setOpen(true);
    else setSent(true);
  }
  async function submit() {
    await send(0, comment.trim());
    setOpen(false); setSent(true);
  }
  const iconBtn = "inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-zinc-400 transition hover:bg-zinc-100 hover:text-zinc-700 disabled:cursor-default dark:hover:bg-zinc-800 dark:hover:text-zinc-200";
  return (
    <div className="flex flex-col items-start gap-2">
      <div className="flex items-center gap-1 text-[11.5px] text-zinc-400">
        {sent ? (
          <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400"><Check className="h-3.5 w-3.5" /> Danke für dein Feedback!</span>
        ) : (
          <>
            <span className="mr-1">Hilfreich?</span>
            <button className={cn(iconBtn, rating === 1 && "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10")} onClick={() => rate(1)} disabled={!!rating} title="Hilfreich"><ThumbsUp className="h-3.5 w-3.5" /></button>
            <button className={cn(iconBtn, rating === -1 && "bg-rose-50 text-rose-600 dark:bg-rose-500/10")} onClick={() => rate(-1)} disabled={!!rating} title="Nicht hilfreich"><ThumbsDown className="h-3.5 w-3.5" /></button>
            {!rating && <button className={iconBtn} onClick={() => setOpen((o) => !o)} title="Kommentar schreiben"><MessageSquarePlus className="h-3.5 w-3.5" /></button>}
          </>
        )}
      </div>
      {open && !sent && (
        <div className="flex w-full max-w-lg items-end gap-2">
          <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2} maxLength={2000} autoFocus
            placeholder={rating === -1 ? "Was war falsch oder hat gefehlt? (optional, anonym)" : "Dein Kommentar (anonym)"}
            className="min-w-0 flex-1 resize-none rounded-xl border border-zinc-200 bg-white px-3 py-2 text-[13px] outline-none focus:border-accent-400 dark:border-zinc-700 dark:bg-zinc-900" />
          <button onClick={submit} disabled={!comment.trim()} className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-xl bg-accent-600 px-3 text-xs font-semibold text-white transition hover:bg-accent-700 disabled:opacity-40">
            <Send className="h-3.5 w-3.5" /> Senden
          </button>
        </div>
      )}
    </div>
  );
}
