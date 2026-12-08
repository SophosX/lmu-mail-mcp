import { ArrowRight, Award, CalendarDays, ChevronDown, Download, Eye, FileArchive, FileText, FolderOpen, Info, Layers, Lock, Mail, MessageCircle, ScrollText, Sparkles, Stethoscope } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Header } from "../components/Header";
import { Logo } from "../components/Logo";
import { AiAnswer } from "../components/AiAnswer";
import { ActionBar, learnHref } from "../components/ActionBar";
import { AltfrageCard, docHref, HitItem, MailItem, TelegramItem } from "../components/Results";
import { SearchProgress } from "../components/SearchProgress";
import { Timeline } from "../components/Timeline";
import { SearchBox } from "../components/SearchBox";
import { SOURCES, SourceIcon, sourceKey, type SourceKey } from "../components/SourceIcon";
import { Link } from "../components/ui/link";
import { api, ApiError, type AiActions, type Me, type SearchResult, type SyncStatus, type WissenHit } from "../lib/api";
import { navigate, useLocation } from "../lib/router";
import { cn, queryTerms } from "../lib/utils";

type Need = "altfragen" | "telegram";
type Cat = { title: string; icon: typeof Sparkles; tint: string; need?: Need; q: (string | { t: string; need: Need; alt: string })[] };
const CATEGORIES: Cat[] = [
  { title: "Noten & Prüfungen", icon: Award, tint: "text-indigo-600 bg-indigo-50 dark:bg-indigo-500/10 dark:text-indigo-300",
    q: ["Welche Noten habe ich in Modul 23?", "Wann ist meine nächste Klausur?"] },
  { title: "Stundenplan", icon: CalendarDays, tint: "text-emerald-600 bg-emerald-50 dark:bg-emerald-500/10 dark:text-emerald-300",
    q: ["Was habe ich morgen?", "Wo ist mein Seminar am Donnerstag?"] },
  { title: "Lernen", icon: Layers, tint: "text-violet-600 bg-violet-50 dark:bg-violet-500/10 dark:text-violet-300",
    q: ["Erstelle Lernkarten zu den Neurologie-Folien", "Quiz mich zu Herzinsuffizienz"] },
  { title: "Altfragen", icon: ScrollText, tint: "text-fuchsia-600 bg-fuchsia-50 dark:bg-fuchsia-500/10 dark:text-fuchsia-300", need: "altfragen",
    q: ["Altfragen zum Schilddrüsenkarzinom", "Welche Altfragen gibt es zu Amiodaron?"] },
  { title: "Dateien & Zusammenfassungen", icon: FolderOpen, tint: "text-amber-600 bg-amber-50 dark:bg-amber-500/10 dark:text-amber-300",
    q: ["Seminarfolien Psychiatrie", "Zusammenfassung Kardio aus dem Studi-Drive"] },
  { title: "Mail & Telegram", icon: Mail, tint: "text-rose-600 bg-rose-50 dark:bg-rose-500/10 dark:text-rose-300",
    q: ["Was hat mir das Prüfungsamt geschrieben?",
      { t: "Was wurde in der Telegram-Gruppe zur Klausur gesagt?", need: "telegram", alt: "Hat mir jemand wegen der Famulatur geschrieben?" }] },
  { title: "Studienorganisation", icon: Stethoscope, tint: "text-sky-600 bg-sky-50 dark:bg-sky-500/10 dark:text-sky-300",
    q: ["Wie melde ich mich fürs PJ an?", "Famulatur im Ausland anrechnen lassen"] },
  { title: "Fachfragen", icon: Sparkles, tint: "text-cyan-600 bg-cyan-50 dark:bg-cyan-500/10 dark:text-cyan-300",
    q: ["Nebenwirkungen von Amiodaron", "Welche Autoantikörper sind typisch für Lupus?"] },
];
/** Nur Beispiele, die fuer diese Person auch funktionieren (keine Altfragen/Telegram ohne Anbindung). */
function has(me: Me, n: Need) {
  return n === "altfragen" ? !!me.sources?.altfragen : !!me.sources?.telegram;
}
export function categoriesFor(me: Me) {
  return CATEGORIES.filter((c) => !c.need || has(me, c.need))
    .map((c) => ({ ...c, q: c.q.map((x) => (typeof x === "string" ? x : has(me, x.need) ? x.t : x.alt)) }));
}
export function placeholdersFor(me: Me) {
  return categoriesFor(me).flatMap((c) => c.q);
}

type Filter = "alle" | SourceKey;

// Zwischenspeicher fuer Zurueck-Navigation: gleiche Suche innerhalb von 15 min ohne neue Anfrage
const resultCache = new Map<string, { res: SearchResult; mail: SearchResult["mail"] | null; t: number }>();
const isFresh = (t: number) => Date.now() - t < 15 * 60 * 1000;

export function SearchPage({ me, onLogout }: { me: Me; setMe?: (m: Me) => void; onLogout: () => void }) {
  const { params } = useLocation();
  const q = params.get("q") || "";
  const go = (v: string) => navigate(`/?${new URLSearchParams({ q: v })}`);
  if (!q) return <Home me={me} onLogout={onLogout} onSearch={go} />;
  return <ResultsView me={me} onLogout={onLogout} q={q} filter={(params.get("f") || "alle") as Filter} onSearch={go} />;
}

function ModeToggle({ ai }: { ai: Me["ai"] }) {
  if (!ai.available) return null;
  return (
    <div className="inline-flex items-center gap-2 rounded-full bg-zinc-100/80 px-3.5 py-1.5 text-[13px] text-zinc-500 dark:bg-zinc-900">
      <Sparkles className="h-3.5 w-3.5 text-accent-500" />
      {ai.enabled ? <>Mit KI-Antwort <span className="text-zinc-400">· {Math.max(0, ai.limit - ai.used_today)} heute übrig</span></> : "KI-Antworten aus (im Kontomenü einschaltbar)"}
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
      <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center px-5 pt-[10vh] pb-16">
        <Logo size="xl" />
        <p className="mt-3 text-center text-zinc-500 dark:text-zinc-400">
          {first ? `Hallo ${first}! ` : ""}Frag alles rund ums Studium – Noten, Stundenplan, Lernen, Dateien, Mails.
        </p>
        <div className="mt-8 w-full max-w-2xl"><SearchBox onSubmit={onSearch} autoFocus placeholders={placeholdersFor(me)} /></div>
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          <ModeToggle ai={me.ai} />
          <Link to="/fuer-dich" className="inline-flex items-center gap-1.5 rounded-full bg-zinc-100/80 px-3.5 py-1.5 text-[13px] text-zinc-500 transition hover:bg-accent-50 hover:text-accent-700 dark:bg-zinc-900 dark:hover:bg-accent-500/10 dark:hover:text-accent-200">
            <CalendarDays className="h-3.5 w-3.5 text-accent-500" /> Für dich: Termine & Fristen <ArrowRight className="h-3 w-3" />
          </Link>
        </div>
        <h2 className="mt-10 w-full text-[15px] font-semibold tracking-tight">Das kannst du fragen</h2>
        <div className="mt-3 grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
          {categoriesFor(me)
            .map((c) => (
              <div key={c.title} className="group rounded-2xl border border-zinc-200/80 bg-white/70 p-4 text-left backdrop-blur transition hover:border-zinc-300 hover:shadow-[0_4px_20px_-8px_rgba(0,0,0,0.12)] dark:border-zinc-800 dark:bg-zinc-900/50 dark:hover:border-zinc-700">
                <div className="mb-2.5 flex items-center gap-2.5">
                  <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", c.tint)}><c.icon className="h-4 w-4" /></span>
                  <span className="text-[14px] font-semibold">{c.title}</span>
                </div>
                <div className="space-y-1">
                  {c.q.map((q) => (
                    <button key={q} onClick={() => onSearch(q)}
                      className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[13.5px] text-zinc-600 transition hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-100">
                      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-zinc-300 transition group-hover:text-accent-500" />
                      <span className="truncate">{q}</span>
                    </button>
                  ))}
                </div>
              </div>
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
    { k: "drive", text: sync.drive?.files ? `${sync.drive.files} Drive-Dateien` : "Studi-Drive", on: sync.drive?.state === "ok" },
    { k: "lsf", text: "LSF", on: sync.lsf?.state === "ok" },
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
  const [more, setMore] = useState(false);
  const [showOld, setShowOld] = useState(false);
  const [cited, setCited] = useState<string[]>([]);
  const [acts, setActs] = useState<AiActions | null>(null);
  const [personalAi, setPersonalAi] = useState(false);
  const [showPages, setShowPages] = useState(false);
  const localTerms = useMemo(() => queryTerms(q), [q]);
  const terms = res?.terms?.length ? res.terms : localTerms;

  useEffect(() => {
    document.title = `${q} – studi.`;
    setMore(false); setShowOld(false); setErr(null);
    const hit = resultCache.get(q);
    if (hit && isFresh(hit.t)) {
      setRes(hit.res); setMail(hit.mail); setBusy(false);
      return () => { document.title = "studi. – Suche fürs Medizinstudium"; };
    }
    const ac = new AbortController();
    setRes(null); setMail(null); setBusy(true); setCited([]); setShowPages(false);
    api.search(q, "wissen,telegram", ac.signal)
      .then((r) => { setRes(r); resultCache.set(q, { res: r, mail: resultCache.get(q)?.mail ?? null, t: Date.now() }); })
      .catch((e) => { if (e.name !== "AbortError") setErr(e instanceof ApiError ? e.message : "Suche fehlgeschlagen."); })
      .finally(() => { if (!ac.signal.aborted) setBusy(false); });
    api.search(q, "mail", ac.signal).then((r) => {
      const m = r.mail ?? [];
      setMail(m);
      const c = resultCache.get(q);
      if (c) c.mail = m;
    }).catch(() => setMail([]));
    return () => { ac.abort(); document.title = "studi. – Suche fürs Medizinstudium"; };
  }, [q]);

  const wissen = res?.wissen ?? [];
  const byKey = (k: SourceKey) => wissen.filter((h) => sourceKey(h.source, h.scope, h.collection) === k);
  const counts: Record<Filter, number> = {
    alle: 0, web: byKey("web").length, oc: byKey("oc").length, moodle: byKey("moodle").length,
    altfragen: res?.altfragen?.length ?? 0, telegram: res?.telegram?.length ?? 0, mail: mail?.length ?? 0,
    drive: wissen.filter((h) => h.collection === "studi-drive").length, lsf: 0,
  };
  counts.alle = wissen.length + counts.altfragen + counts.telegram + counts.mail;
  counts.web = byKey("web").length;
  const setFilter = (f: Filter) => navigate(`/?${new URLSearchParams(f === "alle" ? { q } : { q, f })}`, true);
  const list = filter === "alle" ? wissen : ["web", "oc", "moodle", "drive"].includes(filter) ? byKey(filter as SourceKey) : [];
  const rank = (h: WissenHit) => { const i = cited.indexOf(h.url); return i < 0 ? 999 : i; };
  const fresh = list.filter((h) => !h.possibly_outdated).map((h, i) => [h, i] as const)
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([h]) => h);   // von der KI zitierte zuerst
  const old = list.filter((h) => h.possibly_outdated);
  const shown = more ? fresh : fresh.slice(0, 7);
  const live = wissen.some((h) => h.live_check);
  const fileIntent = /folie|skript|pdf|unterlag|vorlesung|seminar|pr(ä|ae)sentation|handout|material|slides|datei|download|mitschrift|zusammenfassung|protokoll|lernzettel|übungsbl|uebungsbl|leitfaden|formular|antrag|merkblatt/i.test(q);
  const files = wissen.filter((h) => h.downloadable && !h.possibly_outdated);
  const personal = (res?.telegram?.length ?? 0) + (mail?.length ?? 0) > 0;

  const Personal = () => (
    <div className="space-y-6">
      {(mail?.length ?? 0) > 0 && (
        <div>
          <h3 className="mb-1.5 flex items-center gap-2 text-[13px] font-semibold text-zinc-500"><Mail className="h-3.5 w-3.5" /> In deiner Mail</h3>
          {mail!.slice(0, filter === "mail" ? 20 : 4).map((m) => <MailItem key={`${m.folder}-${m.uid}`} m={m} q={q} />)}
        </div>
      )}
      {(res?.telegram?.length ?? 0) > 0 && (
        <div>
          <h3 className="mb-0.5 flex items-center gap-2 text-[13px] font-semibold text-zinc-500"><MessageCircle className="h-3.5 w-3.5" /> Aus deinen Telegram-Gruppen</h3>
          <div className="divide-y divide-zinc-100 dark:divide-zinc-900">
            {res!.telegram!.slice(0, filter === "telegram" ? 20 : 3).map((m) => <TelegramItem key={`${m.chat_id}-${m.message_id}`} m={m} terms={terms} />)}
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout}>
        <div className="max-w-2xl"><SearchBox initial={q} onSubmit={onSearch} size="md" busy={busy} /></div>
      </Header>
      <div className="sticky top-16 z-20 border-b border-zinc-200/70 bg-white/85 backdrop-blur-xl dark:border-zinc-800/70 dark:bg-zinc-950/80">
        <div className="mx-auto flex max-w-6xl gap-5 overflow-x-auto px-4 sm:px-6 [scrollbar-width:none]">
          {(["alle", "web", "drive", "oc", "moodle", "altfragen", "telegram", "mail"] as Filter[]).map((f) => {
            const n = counts[f];
            const pending = f === "mail" ? mail === null : !res;
            if (f !== "alle" && !pending && n === 0) return null;
            return (
              <button key={f} onClick={() => setFilter(f)}
                className={cn("relative shrink-0 cursor-pointer py-3 text-sm font-medium transition-colors",
                  filter === f ? "text-zinc-900 dark:text-white" : "text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200")}>
                {f === "alle" ? "Alle" : SOURCES[f].label}
                {!pending && n > 0 && f !== "alle" && <span className="ml-1.5 text-xs text-zinc-400">{n}</span>}
                {filter === f && <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-zinc-900 dark:bg-white" />}
              </button>
            );
          })}
        </div>
      </div>

      <main className="mx-auto grid max-w-6xl gap-12 px-4 pb-24 pt-7 sm:px-6 lg:grid-cols-[minmax(0,1fr)_290px]">
        <div className="min-w-0 max-w-[680px]">
          {filter === "alle" && me.sources && /telegram|gruppe|chat/i.test(q) && !me.sources.telegram && (
            <div className="mb-5 flex flex-wrap items-center gap-3 rounded-2xl border border-cyan-200 bg-cyan-50/70 px-4 py-3 text-sm text-cyan-900 dark:border-cyan-500/20 dark:bg-cyan-500/10 dark:text-cyan-100">
              <MessageCircle className="h-4 w-4 shrink-0" />
              <span className="flex-1">{me.sources.telegram_linked ? "Telegram ist verbunden, aber noch keine Gruppe freigegeben – wähle unter Quellen, welche Gruppen durchsucht werden dürfen." : "Dein Telegram ist noch nicht verbunden – dann kann studi. deine Gruppen nicht durchsuchen."}</span>
              <button onClick={() => navigate("/quellen")} className="cursor-pointer rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-700">{me.sources.telegram_linked ? "Gruppen freigeben" : "Telegram verbinden"}</button>
            </div>
          )}
          {filter === "alle" && me.sources && /altfrage|docsdocs|klausurfrage|altklausur/i.test(q) && !me.sources.altfragen && (
            <div className="mb-5 flex items-center gap-3 rounded-2xl border border-violet-200 bg-violet-50/70 px-4 py-3 text-sm text-violet-900 dark:border-violet-500/20 dark:bg-violet-500/10 dark:text-violet-100">
              <ScrollText className="h-4 w-4 shrink-0" />
              <span>Altfragen (docsdocs) sind für dich noch nicht angebunden. Als Alternative kann dir die KI Lernkarten und ein Quiz aus Folien oder Zusammenfassungen erstellen.</span>
            </div>
          )}
          {filter === "alle" && (
            <AiAnswer q={q} ai={me.ai} onCited={setCited} onActions={setActs} onPersonal={setPersonalAi}
              footer={res ? <ActionBar acts={acts} q={q} timeline={res.timeline ?? []} files={fileIntent ? files : []} aiOn /> : null} />
          )}
          {filter === "alle" && res && !(me.ai.available && me.ai.enabled) && (
            <div className="mb-7"><ActionBar acts={null} q={q} timeline={res.timeline ?? []} files={fileIntent ? files : []} aiOn={false} /></div>
          )}
          {filter === "alle" && fileIntent && files.length > 0 && (
            <section className="mb-8 rounded-2xl border border-zinc-200/80 p-4 dark:border-zinc-800">
              <div className="mb-2 flex items-center justify-between gap-3">
                <h2 className="flex items-center gap-2 text-[15px] font-semibold"><FileText className="h-4 w-4 text-zinc-400" /> Dateien</h2>
                {files.length >= 2 && (
                  <a href={api.zipUrl(files.slice(0, 25).map((f) => f.url))} className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-zinc-700 dark:bg-white dark:text-zinc-900">
                    <FileArchive className="h-3.5 w-3.5" /> Alle herunterladen
                  </a>
                )}
              </div>
              <ul className="divide-y divide-zinc-100 dark:divide-zinc-900">
                {files.slice(0, 8).map((f) => {
                  const segs = f.title.split(" › ");
                  return (
                    <li key={f.url} className="flex items-center gap-3 py-2.5">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-rose-50 text-[10px] font-bold text-rose-600 dark:bg-rose-500/10 dark:text-rose-400">PDF</span>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-medium">{(f.display_title || f.title).split(" › ").pop()}</div>
                        <div className="truncate text-xs text-zinc-400">{segs.length > 1 ? segs.slice(0, -1).join(" › ") : f.collection}</div>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        <a href={docHref(f.url, q)} onClick={(e) => { e.preventDefault(); navigate(docHref(f.url, q)); }} title="Ansehen" className="rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-white"><Eye className="h-4 w-4" /></a>
                        {me.ai.available && me.ai.enabled && (
                          <a href={learnHref(f.url, "karten")} onClick={(e) => { e.preventDefault(); navigate(learnHref(f.url, "karten")); }} title="Lernen (Karten & Quiz)" className="rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-white"><Layers className="h-4 w-4" /></a>
                        )}
                        <a href={api.fileUrl(f.url)} title="Herunterladen" className="rounded-lg p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-white"><Download className="h-4 w-4" /></a>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          {filter === "alle" && (res?.timeline?.length ?? 0) > 0 && <Timeline items={res!.timeline!} q={q} compact={me.ai.available && me.ai.enabled} />}
          {err && <div className="rounded-2xl bg-rose-50 p-4 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
          {!res && !err && !(me.ai.available && me.ai.enabled) && <SearchProgress q={q} mainDone={!!res} mailDone={mail !== null} />}


          {res && list.length > 0 && filter === "alle" && personalAi && !showPages && (
            <button onClick={() => setShowPages(true)} className="flex w-full cursor-pointer items-center justify-between rounded-2xl border border-dashed border-zinc-200 px-4 py-3 text-sm text-zinc-500 transition hover:border-zinc-300 hover:text-zinc-800 dark:border-zinc-800 dark:hover:text-zinc-200">
              <span>Gefundene Seiten anzeigen ({list.length})</span><ChevronDown className="h-4 w-4" />
            </button>
          )}
          {res && list.length > 0 && !(filter === "alle" && personalAi && !showPages) && (
            <section>
              <div className="mb-1 flex items-baseline justify-between">
                <h2 className="text-[15px] font-semibold">{filter === "alle" ? "Quellen" : SOURCES[filter as SourceKey].label}</h2>
                {live && <span className="text-xs text-zinc-400">Webseiten gerade live geprüft</span>}
              </div>
              <div>{shown.map((h) => <HitItem key={h.url} h={h} terms={terms} q={q} cited={cited.includes(h.url) ? cited.indexOf(h.url) + 1 : undefined} />)}</div>
              {fresh.length > shown.length && (
                <button onClick={() => setMore(true)} className="mt-1 cursor-pointer rounded-xl px-3 py-2 text-sm font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 dark:hover:bg-zinc-900 dark:hover:text-zinc-200">
                  {fresh.length - shown.length} weitere Treffer
                </button>
              )}
              {old.length > 0 && (
                <div className="mt-4 border-t border-zinc-100 pt-3 dark:border-zinc-900">
                  <button onClick={() => setShowOld(!showOld)} className="flex cursor-pointer items-center gap-1.5 text-sm font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
                    <ChevronDown className={cn("h-4 w-4 transition", showOld && "rotate-180")} />
                    Ältere Treffer ({old.length}) <span className="font-normal text-zinc-400">– betreffen vergangene Semester oder Termine</span>
                  </button>
                  {showOld && <div className="mt-1 opacity-80">{old.map((h) => <HitItem key={h.url} h={h} terms={terms} q={q} />)}</div>}
                </div>
              )}
            </section>
          )}

          {(filter === "alle" || filter === "altfragen") && (res?.altfragen?.length ?? 0) > 0 && (
            <section className="mt-9">
              <h2 className="mb-3 flex items-center gap-2 text-[15px] font-semibold"><SourceIcon k="altfragen" size="sm" /> Passende Altfragen</h2>
              <div className="space-y-2.5">{res!.altfragen!.map((a) => <AltfrageCard key={a.id} a={a} terms={terms} />)}</div>
            </section>
          )}

          {personal && <section className={cn("mt-10 border-t border-zinc-100 pt-6 dark:border-zinc-900", filter === "alle" && "lg:hidden")}><Personal /></section>}

          {res && counts.alle === 0 && mail !== null && (
            <div className="py-16 text-center">
              <p className="text-lg font-medium">Nichts gefunden für „{q}“</p>
              <p className="mt-2 text-sm text-zinc-500">Versuch andere Wörter oder nur das wichtigste Stichwort.</p>
            </div>
          )}
          {res?.notes && res.notes.filter((n) => !n.includes("altfragen_suche") && !n.includes("telegram_manage")).length > 0 && (
            <p className="mt-8 flex gap-2 text-xs text-zinc-400"><Info className="mt-px h-3.5 w-3.5 shrink-0" />
              {res.notes.filter((n) => !n.includes("altfragen_suche") && !n.includes("telegram_manage")).join(" ")}</p>
          )}
        </div>

        {filter === "alle" && (
          <aside className="hidden lg:block">
            <div className="sticky top-36 space-y-6">
              {personal ? (
                <div className="rounded-2xl border border-zinc-200/80 p-4 dark:border-zinc-800">
                  <div className="mb-3 flex items-center gap-1.5 text-xs font-medium text-zinc-400"><Lock className="h-3 w-3" /> Nur für dich sichtbar</div>
                  <Personal />
                </div>
              ) : mail === null ? <div className="skeleton h-28 rounded-2xl" /> : null}
            </div>
          </aside>
        )}
      </main>
    </div>
  );
}
