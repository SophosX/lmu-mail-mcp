import { escapeRegExp } from "../lib/utils";

function markTerms(text: string, terms: string[], keyBase: string): React.ReactNode[] {
  if (!terms.length || !text) return [text];
  const re = new RegExp(`(${terms.map(escapeRegExp).join("|")})[\\p{L}\\p{N}]*`, "giu");
  const out: React.ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    const i = m.index ?? 0;
    if (i > last) out.push(text.slice(last, i));
    out.push(<mark key={`${keyBase}-${i}`}>{m[0]}</mark>);
    last = i + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** Markiert Suchbegriffe (Wortanfaenge); «…» aus FTS-Ausschnitten wird ebenfalls als Markierung dargestellt. */
export function Highlight({ text, terms }: { text: string; terms: string[] }) {
  if (!text) return null;
  const parts = text.split(/«([^«»]{1,80})»/g);
  return (
    <>
      {parts.map((p, i) => (i % 2 === 1 ? <mark key={`m${i}`}>{p}</mark> : <span key={`t${i}`}>{markTerms(p, terms, `t${i}`)}</span>))}
    </>
  );
}
