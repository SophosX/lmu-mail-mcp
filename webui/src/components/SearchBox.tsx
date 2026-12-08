import { ArrowRight, Loader2, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "../lib/utils";

export function SearchBox({
  initial = "", onSubmit, size = "lg", autoFocus, busy, placeholders,
}: { initial?: string; onSubmit: (q: string) => void; size?: "lg" | "md"; autoFocus?: boolean; busy?: boolean; placeholders?: string[] }) {
  const [q, setQ] = useState(initial);
  const [ph, setPh] = useState("");
  useEffect(() => {   // Platzhalter tippt reihum Beispiele vor
    if (!placeholders?.length) return;
    let i = Math.floor(Math.random() * placeholders.length), pos = 0, dir = 1, wait = 0;
    const t = setInterval(() => {
      const target = placeholders[i % placeholders.length];
      if (wait > 0) { wait--; return; }
      pos += dir;
      if (pos >= target.length) { dir = -1; wait = 28; }
      if (pos <= 0) { dir = 1; i++; wait = 4; }
      setPh(target.slice(0, Math.max(0, pos)));
    }, 45);
    return () => clearInterval(t);
  }, [placeholders]);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => setQ(initial), [initial]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement?.tagName !== "INPUT" && document.activeElement?.tagName !== "TEXTAREA") {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const lg = size === "lg";
  return (
    <form
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        const v = q.trim();
        if (v.length >= 2) {
          onSubmit(v);
          ref.current?.blur();
        }
      }}
      className={cn(
        "group relative flex w-full items-center rounded-full border bg-white transition-all dark:bg-zinc-900",
        "border-zinc-200 shadow-[0_1px_6px_rgba(32,33,36,0.06)] hover:shadow-[0_2px_10px_rgba(32,33,36,0.1)]",
        "focus-within:border-accent-300 focus-within:shadow-[0_0_0_4px_rgba(99,102,241,0.12)] dark:border-zinc-800 dark:focus-within:border-accent-500/60",
        lg ? "h-14 pl-5 pr-2" : "h-11 pl-4 pr-1.5",
      )}
    >
      {busy ? (
        <Loader2 className={cn("shrink-0 animate-spin text-accent-500", lg ? "h-5 w-5" : "h-4 w-4")} />
      ) : (
        <Search className={cn("shrink-0 text-zinc-400", lg ? "h-5 w-5" : "h-4 w-4")} />
      )}
      <input
        ref={ref}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        autoFocus={autoFocus}
        enterKeyHint="search"
        placeholder={placeholders?.length ? (ph ? `${ph}▏` : "Frag einfach …") : "Frag einfach – z. B. „Wann ist meine nächste Klausur?“"}
        aria-label="Suche"
        className={cn("h-full min-w-0 flex-1 bg-transparent px-3 outline-none placeholder:text-zinc-400 dark:placeholder:text-zinc-500", lg ? "text-[17px]" : "text-[15px]")}
      />
      {q && (
        <button type="button" onClick={() => { setQ(""); ref.current?.focus(); }} aria-label="Leeren"
          className="mr-1 rounded-full p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-600 dark:hover:bg-zinc-800">
          <X className="h-4 w-4" />
        </button>
      )}
      <button type="submit" aria-label="Suchen" disabled={q.trim().length < 2}
        className={cn("flex shrink-0 cursor-pointer items-center justify-center rounded-full bg-accent-600 text-white transition hover:bg-accent-700 disabled:cursor-default disabled:bg-zinc-200 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-500",
          lg ? "h-10 w-10" : "h-8 w-8")}>
        <ArrowRight className={lg ? "h-5 w-5" : "h-4 w-4"} />
      </button>
    </form>
  );
}
