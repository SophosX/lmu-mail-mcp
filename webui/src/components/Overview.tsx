import { AlarmClock, ArrowUpRight, BellRing, CalendarDays, CalendarPlus, ChevronDown, ClipboardList, ExternalLink, Link2, MapPin, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Overview as Ov, type OvEvent, type OvExam, type OvFrist } from "../lib/api";
import { downloadIcs } from "../lib/ics";
import { navigate } from "../lib/router";
import { cn } from "../lib/utils";
import { docHref } from "./Results";

// Zwischenspeicher: Zurueck zur Startseite ohne neue Anfrage (Server cached ebenfalls 10 min)
let cached: { ov: Ov; t: number } | null = null;

const WD = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
const MON = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];

function dayLabel(iso: string, today: string) {
  const d = new Date(iso + "T12:00:00"), t = new Date(today + "T12:00:00");
  const diff = Math.round((d.getTime() - t.getTime()) / 86400000);
  if (diff === 0) return "Heute";
  if (diff === 1) return "Morgen";
  return `${WD[d.getDay()]}, ${d.getDate()}. ${MON[d.getMonth()]}`;
}

function countdown(days: number) {
  if (days <= 0) return "heute";
  if (days === 1) return "morgen";
  if (days < 14) return `in ${days} Tagen`;
  if (days < 60) return `in ${Math.round(days / 7)} Wochen`;
  return `in ${Math.round(days / 30)} Monaten`;
}

function urgency(days: number) {
  return days < 14 ? "text-rose-600 dark:text-rose-400" : days < 45 ? "text-amber-600 dark:text-amber-400" : "text-zinc-400";
}

/** "Fuer dich gerade wichtig": persoenlicher Ueberblick fuer den eigenen Studienabschnitt. */
export function Overview() {
  const [ov, setOv] = useState<Ov | null>(cached && Date.now() - cached.t < 10 * 60 * 1000 ? cached.ov : null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const started = useRef(false);

  function load(refresh = false) {
    setBusy(true);
    setErr("");
    api.overview(refresh)
      .then((o) => { cached = { ov: o, t: Date.now() }; setOv(o); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Fehler"))
      .finally(() => setBusy(false));
  }
  useEffect(() => {
    if (started.current || ov) return;
    started.current = true;
    load();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function choose(stage: string) {
    setBusy(true);
    try { await api.setStage(stage); } catch { /* egal: Ueberblick laedt trotzdem neu */ }
    cached = null;
    load(true);
  }

  if (!ov) {
    return (
      <section className="mt-10 w-full">
        <SectionHead>Für dich gerade wichtig</SectionHead>
        {err ? <p className="mt-3 text-sm text-zinc-500">Überblick gerade nicht verfügbar ({err}).</p> : <Skeleton />}
      </section>
    );
  }

  const deadlines: ((OvFrist & { kind: "frist" }) | (OvExam & { kind: "exam" }))[] = [
    ...ov.exams.map((e) => ({ ...e, kind: "exam" as const })),
    ...ov.fristen.map((f) => ({ ...f, kind: "frist" as const })),
  ].sort((a, b) => a.date.localeCompare(b.date)).slice(0, 7);

  return (
    <section className="mt-10 w-full">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <SectionHead>Für dich gerade wichtig</SectionHead>
        <StagePicker ov={ov} onChoose={choose} disabled={busy} />
        <button onClick={() => load(true)} disabled={busy} title={`Stand ${ov.generated} – neu laden`}
          className="ml-auto inline-flex cursor-pointer items-center gap-1 text-xs text-zinc-400 transition hover:text-zinc-600 disabled:cursor-default dark:hover:text-zinc-200">
          <RefreshCw className={cn("h-3.5 w-3.5", busy && "animate-spin")} /> {ov.generated}
        </button>
      </div>

      {!ov.stage.key && (
        <div className="mt-3 rounded-2xl border border-dashed border-accent-300/70 bg-accent-50/50 p-4 text-sm dark:border-accent-500/30 dark:bg-accent-500/5">
          <p className="mb-2.5 font-medium">In welchem Abschnitt bist du gerade? Dann zeige ich dir die passenden Fristen und Infos.</p>
          <div className="flex flex-wrap gap-2">
            {ov.stages.map((s) => (
              <button key={s.key} onClick={() => choose(s.key)} disabled={busy}
                className="cursor-pointer rounded-full border border-zinc-200 bg-white px-3 py-1 text-[13px] transition hover:border-accent-300 hover:bg-accent-50 dark:border-zinc-700 dark:bg-zinc-900">
                {s.label}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {ov.next.length > 0 && (
          <OvCard icon={CalendarDays} tint="text-emerald-600 bg-emerald-50 dark:bg-emerald-500/10 dark:text-emerald-300" title="Als Nächstes"
            more={{ label: "Ganze Woche", onClick: () => navigate(`/?${new URLSearchParams({ q: "Was habe ich diese Woche im Stundenplan?" })}`) }}>
            <NextList items={ov.next} today={ov.today} />
          </OvCard>
        )}
        {deadlines.length > 0 && (
          <OvCard icon={AlarmClock} tint="text-rose-600 bg-rose-50 dark:bg-rose-500/10 dark:text-rose-300" title="Prüfungen & Fristen">
            <ul className="space-y-2.5">
              {deadlines.map((d, i) => <DeadlineRow key={i} d={d} />)}
            </ul>
          </OvCard>
        )}
        {ov.moodle.length > 0 && (
          <OvCard icon={ClipboardList} tint="text-amber-600 bg-amber-50 dark:bg-amber-500/10 dark:text-amber-300" title="Abgaben & Termine in Moodle">
            <ul className="space-y-2">
              {ov.moodle.map((m, i) => (
                <li key={i} className="text-[13px]">
                  <a href={m.url || "#"} target="_blank" rel="noopener" className="font-medium hover:underline">{m.name}</a>
                  <div className="text-xs text-zinc-400">{[m.time, m.course].filter(Boolean).join(" · ")}</div>
                </li>
              ))}
            </ul>
          </OvCard>
        )}
        {ov.news.length > 0 && (
          <OvCard icon={BellRing} tint="text-sky-600 bg-sky-50 dark:bg-sky-500/10 dark:text-sky-300" title="Neu in deinen Kursen">
            <ul className="space-y-2.5">
              {ov.news.map((n, i) => (
                <li key={i} className="text-[13px]">
                  <button onClick={() => navigate(docHref(n.url, n.title))} className="cursor-pointer text-left font-medium hover:underline">{n.title}</button>
                  <div className="truncate text-xs text-zinc-400">{dayLabel(n.date, ov.today)} · {n.course.replace(/^Allgemeine Informationen (und Ansprechpartner )?des /, "")}</div>
                </li>
              ))}
            </ul>
          </OvCard>
        )}
        {ov.links.length > 0 && (
          <OvCard icon={Link2} tint="text-violet-600 bg-violet-50 dark:bg-violet-500/10 dark:text-violet-300"
            title={ov.stage.label ? `Wichtig für ${ov.stage.label}` : "Wichtige Links"}>
            <ul className="space-y-1">
              {ov.links.slice(0, 6).map((l) => (
                <li key={l.url}>
                  <a href={l.url} target="_blank" rel="noopener"
                    className="group/l flex items-center gap-2 rounded-lg px-1.5 py-1 text-[13px] text-zinc-600 transition hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-800">
                    <ExternalLink className="h-3.5 w-3.5 shrink-0 text-zinc-300 group-hover/l:text-accent-500" />
                    <span className="truncate">{l.titel}</span>
                  </a>
                </li>
              ))}
            </ul>
          </OvCard>
        )}
      </div>
      {ov.notes.length > 0 && <p className="mt-2 text-xs text-zinc-400">{ov.notes.join(" ")}</p>}
      <p className="mt-2 flex items-center gap-1.5 text-[11.5px] text-zinc-400">
        <Sparkles className="h-3 w-3" /> Fristen stammen live aus den offiziellen Seiten und Merkblättern – nur kommende Termine. Im Zweifel die Quelle prüfen.
      </p>
    </section>
  );
}

function SectionHead({ children }: { children: ReactNode }) {
  return <h2 className="text-[15px] font-semibold tracking-tight">{children}</h2>;
}

function StagePicker({ ov, onChoose, disabled }: { ov: Ov; onChoose: (k: string) => void; disabled: boolean }) {
  if (!ov.stage.key) return null;
  return (
    <label className="relative inline-flex items-center gap-1 rounded-full bg-accent-50 px-2.5 py-1 text-xs font-medium text-accent-700 dark:bg-accent-500/10 dark:text-accent-200"
      title={ov.stage.source === "erkannt" ? `Erkannt aus: ${ov.stage.evidence.join(", ")} – hier ändern` : "Selbst gewählt – hier ändern"}>
      {ov.stage.label}
      <span className="font-normal text-accent-500/80">· {ov.stage.source}</span>
      <ChevronDown className="h-3 w-3" />
      <select value={ov.stage.source === "gewählt" ? ov.stage.key : ""} disabled={disabled} onChange={(e) => onChoose(e.target.value)}
        className="absolute inset-0 cursor-pointer opacity-0" aria-label="Studienabschnitt wählen">
        <option value="">Automatisch erkennen{ov.stage.detected_label ? ` (${ov.stage.detected_label})` : ""}</option>
        {ov.stages.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
      </select>
    </label>
  );
}

function OvCard({ icon: Icon, tint, title, children, more }: { icon: typeof CalendarDays; tint: string; title: string; children: ReactNode; more?: { label: string; onClick: () => void } }) {
  return (
    <div className="rounded-2xl border border-zinc-200/80 bg-white/80 p-4 text-left backdrop-blur dark:border-zinc-800 dark:bg-zinc-900/50">
      <div className="mb-3 flex items-center gap-2.5">
        <span className={cn("flex h-7 w-7 items-center justify-center rounded-lg", tint)}><Icon className="h-3.5 w-3.5" /></span>
        <span className="text-[13.5px] font-semibold">{title}</span>
        {more && (
          <button onClick={more.onClick} className="ml-auto inline-flex cursor-pointer items-center gap-0.5 text-xs text-zinc-400 hover:text-accent-600">
            {more.label} <ArrowUpRight className="h-3 w-3" />
          </button>
        )}
      </div>
      {children}
    </div>
  );
}

function NextList({ items, today }: { items: OvEvent[]; today: string }) {
  const groups: { day: string; evs: OvEvent[] }[] = [];
  for (const e of items.slice(0, 5)) {
    const g = groups.find((x) => x.day === e.date);
    if (g) g.evs.push(e); else groups.push({ day: e.date, evs: [e] });
  }
  return (
    <div className="space-y-2.5">
      {groups.map((g) => (
        <div key={g.day}>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-zinc-400">{dayLabel(g.day, today)}</div>
          <ul className="space-y-1.5">
            {g.evs.map((e, i) => (
              <li key={i} className="flex gap-2.5 text-[13px]">
                <span className="w-11 shrink-0 tabular-nums text-zinc-500">{e.start || "–"}</span>
                <div className="min-w-0">
                  <div className={cn("truncate", e.status === "abgesagt" && "line-through opacity-60")} title={e.title}>{e.title}</div>
                  {e.location && <div className="flex items-center gap-1 truncate text-xs text-zinc-400"><MapPin className="h-3 w-3 shrink-0" />{e.location}</div>}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function DeadlineRow({ d }: { d: (OvFrist & { kind: "frist" }) | (OvExam & { kind: "exam" }) }) {
  const dt = new Date(d.date + "T12:00:00");
  const title = d.kind === "frist" ? d.titel : d.title;
  return (
    <li className="group/d flex gap-3">
      <div className="flex w-11 shrink-0 flex-col items-center rounded-lg border border-zinc-200 py-1 leading-none dark:border-zinc-700">
        <span className="text-[10px] font-medium uppercase text-zinc-400">{MON[dt.getMonth()]}</span>
        <span className="mt-0.5 text-[15px] font-semibold tabular-nums">{dt.getDate()}</span>
      </div>
      <div className="min-w-0 flex-1 text-[13px]">
        <div className="font-medium leading-snug">{title}</div>
        <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs text-zinc-400">
          <span className={cn("shrink-0 font-medium", urgency(d.days_left))}>{countdown(d.days_left)}</span>
          <span className="shrink-0">·</span>
          {d.kind === "frist" ? (
            <>
              <button onClick={() => navigate(docHref(d.url, d.titel))} className="min-w-0 cursor-pointer truncate hover:text-accent-600 hover:underline" title={d.text}>
                {d.source_title}
              </button>
              <button onClick={() => downloadIcs(d.date, d.titel, d.text, d.url)} title="In Kalender eintragen (.ics)"
                className="shrink-0 cursor-pointer transition hover:text-accent-600 sm:opacity-0 sm:group-hover/d:opacity-100">
                <CalendarPlus className="h-3.5 w-3.5" />
              </button>
            </>
          ) : (
            <span className="truncate">{[d.start, d.location].filter(Boolean).join(" · ") || "aus deinem Stundenplan"}</span>
          )}
        </div>
      </div>
    </li>
  );
}

function Skeleton() {
  return (
    <div className="mt-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {[0, 1].map((i) => (
          <div key={i} className="rounded-2xl border border-zinc-200/80 bg-white/60 p-4 dark:border-zinc-800 dark:bg-zinc-900/40">
            <div className="mb-3 flex items-center gap-2.5">
              <span className="h-7 w-7 animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-800" />
              <span className="h-3 w-28 animate-pulse rounded bg-zinc-100 dark:bg-zinc-800" />
            </div>
            {[0, 1, 2].map((j) => (
              <div key={j} className="mb-2.5 flex gap-3">
                <span className="h-8 w-11 animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-800" style={{ animationDelay: `${j * 120}ms` }} />
                <div className="flex-1 space-y-1.5">
                  <span className="block h-3 w-4/5 animate-pulse rounded bg-zinc-100 dark:bg-zinc-800" style={{ animationDelay: `${j * 120}ms` }} />
                  <span className="block h-2.5 w-1/2 animate-pulse rounded bg-zinc-100 dark:bg-zinc-800" />
                </div>
              </div>
            ))}
          </div>
        ))}
      </div>
      <p className="mt-2 text-center text-xs text-zinc-400"><span className="shimmer-text">Stelle deinen Überblick zusammen – Stundenplan, Fristen, Neues aus deinen Kursen …</span></p>
    </div>
  );
}
