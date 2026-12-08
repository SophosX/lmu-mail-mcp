import { useEffect, useState } from "react";
import type { AiSource } from "../lib/api";

/** "KI denkt nach": pulsierende Kugel + Live-Ticker, was gerade gelesen bzw. getan wird. */
export function AiThinking({ sources, label }: { sources: AiSource[]; label: string }) {
  const titles = sources.map((s) => s.title.split(" › ").pop() || s.title).filter(Boolean);
  const [i, setI] = useState(0);
  useEffect(() => {
    if (label || titles.length < 2) return;
    const t = setInterval(() => setI((x) => x + 1), 1300);
    return () => clearInterval(t);
  }, [label, titles.length]);
  const line = label ? `${label} …` : titles.length ? `liest: ${titles[i % titles.length]}` : "verbindet die Quellen …";
  return (
    <div className="flex items-center gap-3.5 rounded-2xl bg-gradient-to-r from-accent-50/80 via-violet-50/50 to-transparent px-4 py-3.5 dark:from-accent-500/10 dark:via-violet-500/5">
      <span className="ai-orb h-7 w-7 shrink-0" />
      <div className="min-w-0">
        <div className="text-[13.5px] font-medium text-zinc-800 dark:text-zinc-100">Die KI arbeitet</div>
        <div key={line} className="ticker-in truncate text-[13px] text-zinc-500 dark:text-zinc-400">{line}</div>
      </div>
      <div className="ml-auto flex gap-1">
        {[0, 1, 2].map((d) => <span key={d} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent-400" style={{ animationDelay: `${d * 150}ms` }} />)}
      </div>
    </div>
  );
}
