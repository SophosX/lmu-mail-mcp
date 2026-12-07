import { cn } from "../lib/utils";

export function Logo({ size = "md", className }: { size?: "sm" | "md" | "xl"; className?: string }) {
  const cls = { sm: "text-xl", md: "text-2xl", xl: "text-6xl sm:text-7xl" }[size];
  return (
    <span className={cn("select-none font-bold tracking-[-0.045em] text-zinc-900 dark:text-white", cls, className)}>
      studi<span className="text-accent-600 dark:text-accent-400">.</span>
    </span>
  );
}
