import { ArrowRight, Info, Lock, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Header } from "../components/Header";
import { Logo } from "../components/Logo";
import {
  AltfrageCard, BestPassageCard, HitCard, MailRow, SkeletonResults, TelegramCard,
} from "../components/Results";
import { SearchBox } from "../components/SearchBox";
import { SOURCES, SourceIcon, sourceKey, type SourceKey } from "../components/SourceIcon";
import { Link } from "../components/ui/link";
import { api, ApiError, type Me, type SearchResult, type SyncStatus } from "../lib/api";
import { navigate, useLocation } from "../lib/router";
import { cn, queryTerms } from "../lib/utils";

const EXAMPLES = ["Wann muss ich mich zurückmelden?", "Anmeldung Physikum", "Famulatur Bescheinigung", "PJ im Ausland",
  "Präparierbesteck", "Krankmeldung bei Prüfung"];

type Filter = "alle" | SourceKey;

export function SearchPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const { params } = useLocation();
  const q = params.get("q") || "";
  const go = (v: string) => navigate(`/?${new URLSearchParams({ q: v })}`);
  if (!q) return <Home me={me} onLogout={onLogout} onSearch={go} />;
  return <ResultsView me={me} onLogout={onLogout} q={q} filter={(params.get("f") || "alle") as Filter} onSearch={go} />;
}

function ModeToggle() {
  return (
    <div className="inline-flex rounded-full bg-zinc-100 p-1 text-sm dark:bg-zinc-900">
      <span className="rounded-full bg-white px-4 py-1.5 font-medium text-zinc-900 shadow-sm dark:bg-zinc-800 dark:text-white">Suche</span>
      <span title="Der KI-Modus kommt bald" className="flex cursor-not-allowed items-center gap-1.5 rounded-full px-4 py-1.5 text-zinc-400">
        <Sparkles className="h-3.5 w-3.5" /> KI-Modus <span className="rounded-full bg-zinc-200 px-1.5 text-[10px] font-semibold uppercase tracking-wide text-zinc-500 dark:bg-zinc-800">bald</span>
      </span>
    </div>
  );
}

function Home({ me, onLogout, onSearch }: { me: Me; onLogout: () => void; onSearch: (q: string) => void }) {
  const [sync, setSync] = useState<SyncStatus | null>(null);
  useEffect(() => {
    api.sync().then(setSync).catch(() => {});
  }, []);
  const first = me.name.includes(" ") ? me.name.split(" ")[0] : "";
  return (
    <div className="flex min-h-dvh flex-col">
      <div aria-hidden className="pointer-events-none fixed inset-x-0 top-0 -z-10 h-[560px] bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.12),transparent_65%)] dark:bg-[radial-gradient(ellipse_at_top,rgba(99,102,241,0.18),transparent_65%)]" />
      <Header me={me} onLogout={onLogout} bare />
      <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col items-center px-5 pt-[12vh] pb-16">
        <Logo size="xl" />
        <p className="mt-3 text-center text-zinc-500 dark:text-zinc-400">
          {first ? `Hallo ${first}! ` : ""}Was willst du übers Studium wissen?
        </p>
        <div className="mt-8 w-full"><SearchBox onSubmit={onSearch} autoFocus /></div>
        <div className="mt-5"><ModeToggle /></div>
        <div className="mt-8 flex flex-wrap justify-center gap-2">
          {EXAMPLES.map((e) => (
            <button key={e} onClick={() => onSearch(e)}
              className="cursor-pointer rounded-full border border-zinc-200 bg-white/70 px-3.5 py-1.5 text-sm text-zinc-600 transition hover:border-accent-200 hover:bg-accent-50 hover:text-accent-700 dark:border-zinc-800 dark:bg-zinc-900/50 dark:text-zinc-400 dark:hover:border-accent-500/30 dark:hover:bg-accent-500/10 dark:hover:text-accent-300">
              {e}
            </button>
          ))}
        </div>
        <SyncLine sync={sync} />
      </main>
      <footer className="flex justify-center gap-5 pb-6 text-xs text-zinc-400">
        <span>Studentisches Projekt · kein offizielles LMU-Angebot</span>
        <a href="https://lmu-mail.alexanderfesl.com/datenschutz" className="hover:text-zinc-600">Datenschutz</a>
        <a href="https://lmu-mail.alexanderfesl.com/impressum" className="hover:text-zinc-600">Impressum</a>
      </footer>
    </div>
  );
}

function SyncLine({ sync }: { sync: SyncStatus | null }) {
  if (!sync) return <div className="mt-14 h-10" />;
  const items: { k: SourceKey; text: string; on: boolean }[] = [
    { k: "web", text: `${sync.web.documents.toLocaleString("de-DE")} Seiten`, on: sync.web.state === "ok" },
    { k: "oc", text: sync.oc.state === "ok" ? `OC · ${sync.oc.info_pages} Infos` : "OC", on: sync.oc.state === "ok" },
    { k: "moodle", text: sync.moodle.state === "ok" ? `${(sync.moodle.indexed ?? 0) + (sync.moodle.shared_open_courses ?? 0)} Kurse` : "Moodle", on: sync.moodle.state === "ok" },
    { k: "telegram", text: sync.telegram.state === "ok" ? `${sync.telegram.groups?.length ?? 0} Gruppen` : "Telegram", on: sync.telegram.state === "ok" },
    { k: "mail", text: "Mail", on: true },
  ];
  return (
    <Link to="/quellen" className="group mt-14 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 rounded-2xl px-4 py-3 text-[13px] text-zinc-500 transition hover:bg-zinc-50 dark:hover:bg-zinc-900/60">
      <span className="font-medium text-zinc-400">Durchsucht:</span>
      {items.map((i) => (
        <span key={i.k} className={cn("flex items-center gap-1.5", !i.on && "opacity-40")}>
          <SourceIcon k={i.k} size="sm" className="h-5 w-5" /> {i.text}
        </span>
      ))}
      <ArrowRight className="h-3.5 w-3.5 opacity-0 transition group-hover:opacity-100" />
    </Link>
  );
}

function ResultsView({ me, onLogout, q, filter, onSearch }: { me: Me; onLogout: () => void; q: string; filter: Filter; onSearch: (q: string) => void }) {
  const [res, setRes] = useState<SearchResult | null>(null);
  const [mail, setMail] = useState<SearchResult["mail"] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const localTerms = useMemo(() => queryTerms(q), [q]);
  const terms = res?.terms?.length ? res.terms : localTerms;

  useEffect(() => {
    const ac = new AbortController();
    setRes(null); setMail(null); setErr(null); setBusy(true);
    document.title = `${q} – studi.`;
    api.search(q, "wissen,telegram", ac.signal)
      .then(setRes)
      .catch((e) => { if (e.name !== "AbortError") setErr(e instanceof ApiError ? e.message : "Suche fehlgeschlagen."); })
      .finally(() => { if (!ac.signal.aborted) setBusy(false); });
    api.search(q, "mail", ac.signal).then((r) => setMail(r.mail ?? [])).catch(() => setMail([]));
    return () => { ac.abort(); document.title = "studi. – Suche fürs Medizinstudium"; };
  }, [q]);

  const wissen = res?.wissen ?? [];
  const counts: Record<Filter, number> = {
    alle: 0,
    web: wissen.filter((h) => sourceKey(h.source, h.scope) === "web").length,
    oc: wissen.filter((h) => sourceKey(h.source, h.scope) === "oc").length,
    moodle: wissen.filter((h) => sourceKey(h.source, h.scope) === "moodle").length,
    altfragen: res?.altfragen?.length ?? 0,
    telegram: res?.telegram?.length ?? 0,
    mail: mail?.length ?? 0,
  };
  counts.alle = counts.web + counts.oc + counts.moodle + counts.altfragen + counts.telegram + counts.mail;
  const setFilter = (f: Filter) => navigate(`/?${new URLSearchParams(f === "alle" ? { q } : { q, f })}`, true);
  const shown = filter === "alle" ? wissen : ["web", "oc", "moodle"].includes(filter) ? wissen.filter((h) => sourceKey(h.source, h.scope) === filter) : [];
  const show = (k: Filter) => filter === "alle" || filter === k;

  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout}>
        <div className="max-w-2xl"><SearchBox initial={q} onSubmit={onSearch} size="md" busy={busy} /></div>
      </Header>
      <div className="sticky top-16 z-20 border-b border-zinc-200/70 bg-white/85 backdrop-blur-xl dark:border-zinc-800/70 dark:bg-zinc-950/80">
        <div className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4 py-2 sm:px-6 [scrollbar-width:none]">
          {(["alle", "web", "oc", "moodle", "altfragen", "telegram", "mail"] as Filter[]).map((f) => {
            const n = counts[f];
            const pending = f === "mail" ? mail === null : !res;
            if (f !== "alle" && !pending && n === 0) return null;
            const Icon = f === "alle" ? null : SOURCES[f].icon;
            return (
              <button key={f} onClick={() => setFilter(f)}
                className={cn("flex shrink-0 cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors",
                  filter === f ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800")}>
                {Icon && <Icon className="h-3.5 w-3.5" />}
                {f === "alle" ? "Alle" : SOURCES[f].label}
                {!pending && n > 0 && <span className={cn("text-xs", filter === f ? "opacity-70" : "text-zinc-400")}>{n}</span>}
              </button>
            );
          })}
        </div>
      </div>

      <main className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
        <div className="max-w-2xl lg:ml-[5.25rem]">
          {err && <div className="mt-6 rounded-2xl bg-rose-50 p-4 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
          {!res && !err && <SkeletonResults />}
          {res && (
            <div className="pt-5">
              {res.notes && res.notes.length > 0 && (
                <div className="mb-4 flex gap-2.5 rounded-xl bg-zinc-50 px-4 py-3 text-[13px] leading-snug text-zinc-500 dark:bg-zinc-900 dark:text-zinc-400">
                  <Info className="mt-0.5 h-4 w-4 shrink-0" />
                  <div className="space-y-1">{res.notes.filter((n) => !n.includes("altfragen_suche") && !n.includes("telegram_manage")).map((n, i) => <p key={i}>{n}</p>)}</div>
                </div>
              )}
              {filter === "alle" && res.best_passage && <BestPassageCard p={res.best_passage} terms={terms} q={q} />}

              {shown.length > 0 && (
                <div className="divide-y divide-zinc-100 dark:divide-zinc-900">
                  {shown.slice(0, filter === "alle" ? 5 : 25).map((h) => <HitCard key={h.url} h={h} terms={terms} q={q} />)}
                </div>
              )}

              {show("altfragen") && (res.altfragen?.length ?? 0) > 0 && (
                <Section title="Altfragen" k="altfragen" hint="aus deinem docsdocs-Export">
                  <div className="space-y-3">{res.altfragen!.map((a) => <AltfrageCard key={a.id} a={a} terms={terms} />)}</div>
                </Section>
              )}

              {show("telegram") && (res.telegram?.length ?? 0) > 0 && (
                <Section title="Aus deinen Telegram-Gruppen" k="telegram" hint={<span className="flex items-center gap-1"><Lock className="h-3 w-3" />nur für dich</span>}>
                  <div className="grid gap-3 sm:grid-cols-2">{res.telegram!.slice(0, filter === "alle" ? 4 : 20).map((m) => <TelegramCard key={`${m.chat_id}-${m.message_id}`} m={m} terms={terms} />)}</div>
                </Section>
              )}

              {filter === "alle" && shown.length > 5 && (
                <div className="divide-y divide-zinc-100 dark:divide-zinc-900">
                  {shown.slice(5).map((h) => <HitCard key={h.url} h={h} terms={terms} q={q} />)}
                </div>
              )}

              {show("mail") && (mail?.length ?? 0) > 0 && (
                <Section title="In deiner Mail" k="mail" hint={<span className="flex items-center gap-1"><Lock className="h-3 w-3" />nur für dich</span>}>
                  <div className="-mx-3">{mail!.map((m) => <MailRow key={`${m.folder}-${m.uid}`} m={m} q={q} />)}</div>
                </Section>
              )}
              {filter === "alle" && mail === null && <div className="mt-8 flex items-center gap-2 text-sm text-zinc-400"><span className="skeleton h-4 w-4 rounded-full" /> Mail wird durchsucht …</div>}

              {counts.alle === 0 && mail !== null && (
                <div className="py-16 text-center">
                  <p className="text-lg font-medium">Nichts gefunden für „{q}“</p>
                  <p className="mt-2 text-sm text-zinc-500">Versuch andere Wörter oder eine kürzere Frage – z. B. nur das wichtigste Stichwort.</p>
                </div>
              )}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}

function Section({ title, k, hint, children }: { title: string; k: SourceKey; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="mt-6 border-t border-zinc-100 pt-6 dark:border-zinc-900">
      <h2 className="mb-3.5 flex items-center gap-2.5 text-[15px] font-semibold">
        <SourceIcon k={k} size="sm" /> {title}
        {hint && <span className="ml-auto text-xs font-normal text-zinc-400">{hint}</span>}
      </h2>
      {children}
    </section>
  );
}
