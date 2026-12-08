import { CalendarDays, CheckCircle2, CircleDashed, ExternalLink, Loader2, Lock, RefreshCw, Share2, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { LsfReportButton } from "../components/ActionBar";
import { Header } from "../components/Header";
import { SourceIcon, type SourceKey } from "../components/SourceIcon";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { api, ApiError, type Me, type SyncStatus } from "../lib/api";
import { fmtAgo, fmtDate } from "../lib/utils";

type Tone = "green" | "amber" | "neutral" | "red";

function Status({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  const Icon = { green: CheckCircle2, amber: CircleDashed, neutral: CircleDashed, red: XCircle }[tone];
  return <Badge tone={tone}><Icon className="h-3 w-3" />{children}</Badge>;
}

function SourceCard({ k, title, status, shared, children, action }: {
  k: SourceKey; title: string; status: React.ReactNode; shared: "geteilt" | "privat" | "teils"; children: React.ReactNode; action?: React.ReactNode;
}) {
  return (
    <Card className="flex flex-col p-5">
      <div className="flex items-start gap-3.5">
        <SourceIcon k={k} size="lg" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <h2 className="font-semibold">{title}</h2>
            {status}
          </div>
          <div className="mt-0.5 flex items-center gap-1 text-xs text-zinc-400">
            {shared === "privat" ? <><Lock className="h-3 w-3" /> nur für dich</> : shared === "geteilt" ? <><Share2 className="h-3 w-3" /> für alle Studierenden</> : <><ShieldCheck className="h-3 w-3" /> geteilt, soweit alle es sehen dürfen</>}
          </div>
        </div>
      </div>
      <div className="mt-4 flex-1 space-y-1.5 text-sm text-zinc-600 dark:text-zinc-400">{children}</div>
      {action && <div className="mt-4 border-t border-zinc-100 pt-4 dark:border-zinc-800">{action}</div>}
    </Card>
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-zinc-400">{label}</span>
      <span className="text-right font-medium text-zinc-700 dark:text-zinc-300">{value}</span>
    </div>
  );
}

export function SourcesPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [s, setS] = useState<SyncStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const load = () => api.sync().then(setS).catch((e) => setErr(e instanceof ApiError ? e.message : "Konnte Status nicht laden."));
  useEffect(() => { document.title = "Quellen – studi."; load(); }, []);

  const refresh = async (source: string) => {
    setBusy(source); setNotes([]);
    try {
      const r = await api.refresh(source);
      setNotes(r.notes);
      await load();
    } catch (e) {
      setNotes([e instanceof ApiError ? e.message : "Aktualisieren fehlgeschlagen."]);
    } finally {
      setBusy(null);
    }
  };
  const connectTelegram = async () => {
    setBusy("telegram");
    const win = window.open("about:blank", "_blank");
    try {
      const r = await api.telegramLink();
      if (win) win.location.href = r.url; else location.href = r.url;
    } catch (e) {
      win?.close();
      setNotes([e instanceof ApiError ? e.message : "Telegram-Link konnte nicht erstellt werden."]);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="min-h-dvh bg-zinc-50/60 dark:bg-zinc-950">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-5xl px-5 pb-24 pt-10">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">Deine Quellen</h1>
            <p className="mt-2 max-w-xl text-zinc-500">
              Was studi. für dich durchsucht. Webseiten, OC-Infos und offene Moodle-Kurse teilen sich alle – deine Mail, Telegram und Noten bleiben privat.
            </p>
          </div>
          <Button variant="outline" onClick={() => refresh("all")} disabled={!!busy}>
            {busy === "all" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />} Alles aktualisieren
          </Button>
        </div>
        {s && (s.telegram.state !== "ok" || s.altfragen.state !== "ok") && (
          <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-amber-200 bg-amber-50/70 px-5 py-3.5 text-sm text-amber-900 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-100">
            <span className="font-semibold">Noch nicht verbunden:</span>
            {s.telegram.state !== "ok" && (
              <button onClick={connectTelegram} className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-white px-3 py-1 text-xs font-semibold text-cyan-700 shadow-sm hover:bg-cyan-50 dark:bg-zinc-900 dark:text-cyan-300">
                <ExternalLink className="h-3 w-3" /> Telegram verbinden
              </button>
            )}
            {s.altfragen.state !== "ok" && <span className="text-xs">Altfragen (docsdocs) – Anbindung noch nicht verfügbar</span>}
          </div>
        )}
        {notes.length > 0 && (
          <div className="mt-6 animate-fade-in space-y-1 rounded-2xl bg-accent-50 px-5 py-4 text-sm text-accent-900 dark:bg-accent-500/10 dark:text-accent-200">
            {notes.map((n, i) => <p key={i}>{n}</p>)}
          </div>
        )}
        {err && <div className="mt-6 rounded-2xl bg-rose-50 p-4 text-sm text-rose-700">{err}</div>}
        {!s && !err && <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <div key={i} className="skeleton h-52 rounded-2xl" />)}</div>}
        {s && (
          <div className="mt-8 grid animate-fade-in gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <SourceCard k="web" title="Webseiten" shared="geteilt"
              status={<Status tone={s.web.state === "ok" ? "green" : "neutral"}>{s.web.state === "ok" ? "aktiv" : "leer"}</Status>}>
              <Row label="Seiten & PDFs" value={s.web.documents.toLocaleString("de-DE")} />
              <Row label="Quellen" value={s.web.sources} />
              <Row label="Index aktualisiert" value={s.web.last_update ? fmtAgo(s.web.last_update) : "–"} />
              <p className="pt-1 text-xs text-zinc-400">Fakultät, MeCuM, Fachschaft, IMPP, Landesprüfungsamt, Studierendenwerk u. a. – Top-Treffer werden bei jeder Suche live geprüft.</p>
            </SourceCard>

            <SourceCard k="oc" title="OC-Portal" shared="teils"
              status={<Status tone={s.oc.state === "ok" ? "green" : s.oc.state === "unbekannt" ? "amber" : "neutral"}>{s.oc.state === "ok" ? "verbunden" : s.oc.state === "unbekannt" ? "wird geprüft" : "kein Zugang"}</Status>}
              action={<Button variant="secondary" size="sm" onClick={() => refresh("calendar")} disabled={!!busy}>
                {busy === "calendar" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CalendarDays className="h-4 w-4" />} Stundenplan neu laden
              </Button>}>
              <Row label="Infoseiten (geteilt)" value={s.oc.info_pages} />
              <Row label="Stundenplan-Termine" value={s.oc.calendar_events ?? "–"} />
              <Row label="Stundenplan geladen" value={s.oc.calendar_last_fetch ? fmtAgo(s.oc.calendar_last_fetch) : "–"} />
              <Row label="Uni-VPN gültig bis" value={s.oc.vpn_valid_until ? fmtDate(s.oc.vpn_valid_until) : "–"} />
            </SourceCard>

            <SourceCard k="moodle" title="Med.Moodle" shared="teils"
              status={<Status tone={s.moodle.state === "ok" ? "green" : s.moodle.state === "aus" ? "neutral" : "red"}>{s.moodle.state === "ok" ? "verbunden" : s.moodle.state === "aus" ? "aus" : "Fehler"}</Status>}
              action={<Button variant="secondary" size="sm" onClick={() => refresh("moodle")} disabled={!!busy}>
                {busy === "moodle" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />} Kurse aktualisieren
              </Button>}>
              {s.moodle.state === "ok" ? <>
                <Row label="Deine Kurse" value={s.moodle.courses} />
                <Row label="davon durchsuchbar" value={s.moodle.indexed} />
                <Row label="offene Kurse (geteilt)" value={`+ ${s.moodle.shared_open_courses}`} />
                <Row label="zuletzt indexiert" value={s.moodle.last_update ? fmtAgo(s.moodle.last_update) : "–"} />
              </> : <p className={s.moodle.state === "aus" ? "" : "text-rose-600"}>{s.moodle.detail}</p>}
            </SourceCard>

            <SourceCard k="telegram" title="Telegram" shared="privat"
              status={<Status tone={s.telegram.state === "ok" ? "green" : "neutral"}>{s.telegram.state === "ok" ? "verbunden" : "nicht verbunden"}</Status>}
              action={<Button variant={s.telegram.state === "ok" ? "secondary" : "primary"} size="sm" onClick={connectTelegram} disabled={!!busy}>
                {busy === "telegram" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ExternalLink className="h-4 w-4" />}
                {s.telegram.state === "ok" ? "Gruppen verwalten" : "Telegram verbinden"}
              </Button>}>
              {s.telegram.state === "ok" ? <>
                <Row label="Konto" value={s.telegram.account} />
                <Row label="freigegebene Gruppen" value={s.telegram.groups?.length ?? 0} />
                {(s.telegram.groups ?? []).slice(0, 4).map((g) => <div key={g} className="truncate pl-2 text-xs text-zinc-500">· {g}</div>)}
              </> : <p>Verbinde dein Telegram per QR-Code und wähle selbst, welche Gruppen durchsucht werden dürfen.</p>}
            </SourceCard>

            <SourceCard k="altfragen" title="Altfragen" shared="privat"
              status={<Status tone={s.altfragen.state === "ok" ? "green" : "amber"}>{s.altfragen.state === "ok" ? "freigeschaltet" : "noch nicht angebunden"}</Status>}>
              {s.altfragen.state === "ok" ? <>
                <Row label="Fragen" value={s.altfragen.questions.toLocaleString("de-DE")} />
                <Row label="Fächer" value={s.altfragen.subjects} />
              </> : <p>Altfragen aus <b>docsdocs</b> sind für dich noch nicht angebunden. Bis dahin: Lernkarten und Quiz aus Folien und Zusammenfassungen über die KI.</p>}
            </SourceCard>

            <SourceCard k="lsf" title="LSF (Notenspiegel)" shared="privat"
              status={<Status tone={s.lsf?.state === "ok" ? "green" : "amber"}>{s.lsf?.state === "ok" ? "verbunden" : "noch nicht geprüft"}</Status>}
              action={<Button variant="secondary" size="sm" onClick={() => refresh("lsf")} disabled={!!busy}>
                {busy === "lsf" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />} Jetzt prüfen
              </Button>}>
              <p>Offizieller Notenspiegel des Prüfungsamts – die KI liest ihn bei Notenfragen live (über dein Uni-VPN).</p>
              {s.lsf?.last_check && <Row label="zuletzt verbunden" value={fmtAgo(s.lsf.last_check)} />}
              {(s.lsf?.programs ?? []).map((p) => <div key={p} className="truncate pl-2 text-xs text-zinc-500">· {p}</div>)}
              <div className="flex flex-wrap gap-2 pt-1">
                {[["Bescheinigung über Leistungsnachweise", "Bescheinigung (PDF)"], ["Leistungsübersicht", "Leistungsübersicht (PDF)"]].map(([r, l]) => (
                  <LsfReportButton key={r} report={r} label={l}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs font-medium text-zinc-700 transition hover:border-accent-300 hover:bg-accent-50 hover:text-accent-700 disabled:opacity-70 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300" />
                ))}
              </div>
            </SourceCard>

            <SourceCard k="drive" title="Studi-Drive" shared="geteilt"
              status={<Status tone={s.drive?.state === "ok" ? "green" : "neutral"}>{s.drive?.state === "ok" ? "aktiv" : "wird eingerichtet"}</Status>}>
              <p>Zusammenfassungen & Material von Studierenden (Google Drive) – durchsuchbar, Download direkt bei Google.</p>
              <Row label="Dateien" value={(s.drive?.files ?? 0).toLocaleString("de-DE")} />
              <Row label="zuletzt abgeglichen" value={s.drive?.last_update ? fmtAgo(s.drive.last_update) : "–"} />
            </SourceCard>

            <SourceCard k="mail" title="LMU-Mail" shared="privat"
              status={<Status tone="green">verbunden</Status>}>
              <Row label="Postfach" value={<span className="break-all">{s.mail.address}</span>} />
              <p className="pt-1 text-xs text-zinc-400">Wird bei jeder Suche live durchsucht, nichts davon wird gespeichert.</p>
            </SourceCard>
          </div>
        )}
      </main>
    </div>
  );
}
