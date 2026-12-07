import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Suchbegriffe fuer Markierungen: Woerter ab 3 Zeichen, auf Wortstamm gekuerzt (Rückmeldung ~ Rückmeldungen). */
export function queryTerms(q: string): string[] {
  const stop = new Set(["wie", "was", "wann", "wo", "wer", "der", "die", "das", "und", "oder", "ich", "mich", "mir",
    "ein", "eine", "einen", "für", "fur", "mit", "von", "zum", "zur", "den", "dem", "des", "ist", "sind", "bei", "auf",
    "muss", "kann", "gibt", "es", "im", "in", "an", "am", "bis", "nach", "über", "welche", "welcher", "bekomme"]);
  return Array.from(new Set(
    q.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter((w) => w.length >= 3 && !stop.has(w))
      .map((w) => (w.length > 6 ? w.slice(0, Math.max(5, w.length - 3)) : w)),
  ));
}

export function escapeRegExp(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

const MONTHS = ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sep.", "Okt.", "Nov.", "Dez."];

/** "2026-12-07 22:13" / ISO -> "7. Dez. 2026" (mit Uhrzeit, wenn withTime) */
export function fmtDate(s?: string | null, withTime = false): string {
  if (!s) return "";
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/);
  if (!m) return s;
  const [, y, mo, d, h, mi] = m;
  const base = `${Number(d)}. ${MONTHS[Number(mo) - 1]} ${y}`;
  return withTime && h ? `${base}, ${h}:${mi}` : base;
}

/** relative Zeitangabe fuer "zuletzt geprueft" */
export function fmtAgo(s?: string | null): string {
  if (!s) return "";
  const t = new Date(s.replace(" ", "T"));
  if (isNaN(t.getTime())) return s;
  const min = Math.round((Date.now() - t.getTime()) / 60000);
  if (min < 1) return "gerade eben";
  if (min < 60) return `vor ${min} Min.`;
  const h = Math.round(min / 60);
  if (h < 24) return `vor ${h} Std.`;
  const d = Math.round(h / 24);
  return d === 1 ? "gestern" : `vor ${d} Tagen`;
}
