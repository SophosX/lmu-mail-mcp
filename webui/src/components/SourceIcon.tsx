import { Award, FolderOpen, Globe, GraduationCap, Mail, MessageCircle, ScrollText, Stethoscope } from "lucide-react";
import { cn } from "../lib/utils";

export type SourceKey = "web" | "oc" | "moodle" | "altfragen" | "telegram" | "mail" | "lsf" | "drive";

export const SOURCES: Record<SourceKey, { label: string; icon: typeof Globe; tint: string }> = {
  web: { label: "Web", icon: Globe, tint: "bg-sky-50 text-sky-600 dark:bg-sky-500/10 dark:text-sky-400" },
  oc: { label: "OC", icon: Stethoscope, tint: "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-400" },
  moodle: { label: "Moodle", icon: GraduationCap, tint: "bg-orange-50 text-orange-600 dark:bg-orange-500/10 dark:text-orange-400" },
  altfragen: { label: "Altfragen", icon: ScrollText, tint: "bg-violet-50 text-violet-600 dark:bg-violet-500/10 dark:text-violet-400" },
  telegram: { label: "Telegram", icon: MessageCircle, tint: "bg-cyan-50 text-cyan-600 dark:bg-cyan-500/10 dark:text-cyan-400" },
  mail: { label: "Mail", icon: Mail, tint: "bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-400" },
  lsf: { label: "LSF", icon: Award, tint: "bg-indigo-50 text-indigo-600 dark:bg-indigo-500/10 dark:text-indigo-400" },
  drive: { label: "Studi-Drive", icon: FolderOpen, tint: "bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-400" },
};

export function sourceKey(source: string, scope?: string, collection?: string): SourceKey {
  if (collection === "studi-drive") return "drive";
  const s = (scope || source).toLowerCase();
  if (s === "mail") return "mail";
  if (s === "telegram") return "telegram";
  if (s.startsWith("moodle")) return "moodle";
  if (s === "oc" || s.startsWith("oc")) return "oc";
  if (s.startsWith("altfragen")) return "altfragen";
  return "web";
}

/** Kurznamen der Web-Quellen (ids aus deploy/wissen_quellen.json) */
export const COLLECTIONS: Record<string, string> = {
  fakultaet: "Medizinische Fakultät",
  mecum: "MeCuM",
  "lmu-studium": "LMU Studium",
  fachschaft: "Fachschaft Medizin",
  impp: "IMPP",
  lpa: "Landesprüfungsamt",
  aeappro: "ÄApprO",
  pjportal: "PJ-Portal",
  studierendenwerk: "Studierendenwerk",
  "oc-intern": "OC – Infoseiten",
  "studi-drive": "Studi-Drive (Zusammenfassungen)",
};

export function SourceIcon({ k, className, size = "md" }: { k: SourceKey; className?: string; size?: "sm" | "md" | "lg" }) {
  const { icon: Icon, tint } = SOURCES[k];
  const box = { sm: "h-6 w-6 rounded-md", md: "h-8 w-8 rounded-lg", lg: "h-11 w-11 rounded-xl" }[size];
  const ic = { sm: "h-3.5 w-3.5", md: "h-4 w-4", lg: "h-5 w-5" }[size];
  return (
    <span className={cn("inline-flex shrink-0 items-center justify-center", box, tint, className)}>
      <Icon className={ic} strokeWidth={2} />
    </span>
  );
}

