import { Award, Bot, CalendarDays, Check, Copy, ExternalLink, FileText, KeyRound, Layers, Loader2, Mail, MessageCircle, ScrollText, ShieldCheck, Terminal, Unplug } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Header } from "../components/Header";
import { Badge } from "../components/ui/badge";
import { Card } from "../components/ui/card";
import { api, type Connection, type Me } from "../lib/api";
import { cn } from "../lib/utils";

const SCOPE_LABEL: Record<string, string> = {
  "mail:read": "Lesen", "mail:organize": "Ordnen & Entwürfe", "mail:send": "Senden", "oc:book": "OC-Kurse buchen",
};

type Client = { key: string; name: string; steps: ReactNode[]; code?: (url: string) => string };
const CLIENTS: Client[] = [
  {
    key: "claude", name: "Claude",
    steps: [
      <>In <b>claude.ai</b> (oder der Desktop-App): <b>Einstellungen → Konnektoren → „Benutzerdefinierten Konnektor hinzufügen“</b>.</>,
      <>Name z. B. <b>LMU</b>, als Adresse die Server-Adresse oben einfügen.</>,
      <>Auf <b>Verbinden</b> klicken, mit deiner LMU-Kennung anmelden und festlegen, was der Assistent darf.</>,
      <>Im Chat über das <b>+</b>-Menü bzw. die Werkzeuge den Konnektor einschalten – danach auch in der Handy-App nutzbar.</>,
    ],
  },
  {
    key: "chatgpt", name: "ChatGPT",
    steps: [
      <><b>Einstellungen → Apps &amp; Konnektoren</b> öffnen (unter „Erweitert“ ggf. den <b>Entwicklermodus</b> aktivieren).</>,
      <><b>Konnektor erstellen</b>: Server-Adresse oben einfügen, Authentifizierung <b>OAuth</b>.</>,
      <>Mit der LMU-Kennung anmelden und Rechte wählen. Verfügbarkeit hängt vom ChatGPT-Abo ab.</>,
    ],
  },
  {
    key: "code", name: "Claude Code",
    steps: [<>Im Terminal ausführen, danach in Claude Code <code>/mcp</code> aufrufen und anmelden:</>],
    code: (u) => `claude mcp add --transport http lmu-mail ${u}`,
  },
  {
    key: "cursor", name: "Cursor",
    steps: [<><b>Settings → MCP → „Add new MCP server“</b> und folgendes eintragen, dann beim ersten Aufruf anmelden:</>],
    code: (u) => `{\n  "mcpServers": {\n    "lmu-mail": { "url": "${u}" }\n  }\n}`,
  },
  {
    key: "other", name: "n8n & eigene Agenten",
    steps: [
      <>Unter <b>Mein Konto</b> (Link unten) einen persönlichen <b>API-Schlüssel</b> erstellen.</>,
      <>Als MCP-Server „Streamable HTTP“ mit der Adresse oben und dem Header <code>Authorization: Bearer DEIN_SCHLÜSSEL</code> eintragen.</>,
    ],
  },
];

const CAPS: { icon: typeof Mail; tint: string; title: string; text: string; ex: string }[] = [
  { icon: Mail, tint: "text-rose-600 bg-rose-50 dark:bg-rose-500/10 dark:text-rose-300", title: "LMU-Postfach",
    text: "Mails lesen, durchsuchen, zusammenfassen, sortieren, Entwürfe schreiben – und mit dem Recht „Senden“ auch beantworten.",
    ex: "Fass mir alle Mails vom Prüfungsamt aus diesem Semester zusammen." },
  { icon: CalendarDays, tint: "text-emerald-600 bg-emerald-50 dark:bg-emerald-500/10 dark:text-emerald-300", title: "Stundenplan & OC",
    text: "Termine und Räume, gebuchte Kurse, Kursdateien, Prüfungsankündigungen – Kurse buchen nur nach deiner ausdrücklichen Bestätigung.",
    ex: "Was habe ich nächste Woche, und wo muss ich hin?" },
  { icon: Award, tint: "text-indigo-600 bg-indigo-50 dark:bg-indigo-500/10 dark:text-indigo-300", title: "Noten & LSF",
    text: "Offizieller Notenspiegel, Klausurergebnisse aus dem OC mit Jahrgangsvergleich, Bescheinigung über Leistungsnachweise als PDF.",
    ex: "Wie stehe ich in Modul 23 im Vergleich zum Jahrgang?" },
  { icon: Layers, tint: "text-violet-600 bg-violet-50 dark:bg-violet-500/10 dark:text-violet-300", title: "Moodle & Lernen",
    text: "Kursinhalte, Folien und Skripte lesen oder herunterladen, Ankündigungen, Abgaben – daraus Lernkarten, Quiz und Zusammenfassungen.",
    ex: "Mach mir 20 Lernkarten aus den Neurologie-Seminarfolien." },
  { icon: FileText, tint: "text-sky-600 bg-sky-50 dark:bg-sky-500/10 dark:text-sky-300", title: "Wissen & Fristen",
    text: "LMU-, Fakultäts- und Fachschaftsseiten, Merkblätter, Studi-Drive-Zusammenfassungen und dein persönlicher Überblick mit kommenden Fristen.",
    ex: "Welche Fristen kommen für mich als Nächstes – und was muss ich dafür tun?" },
  { icon: MessageCircle, tint: "text-cyan-600 bg-cyan-50 dark:bg-cyan-500/10 dark:text-cyan-300", title: "Telegram & Altfragen",
    text: "Deine freigegebenen Telegram-Gruppen durchsuchen (nur lesen) und – falls für dich angebunden – Altfragen nach Fach.",
    ex: "Was wurde in der Semestergruppe zur Klausur gesagt?" },
];

/** Tab "KI-Assistenten": studi./LMU-Bruecke per Connector/MCP in Claude, ChatGPT, Cursor & Co. nutzen. */
export function AssistantsPage({ me, onLogout }: { me: Me; onLogout: () => void }) {
  const [info, setInfo] = useState<{ mcp_url: string; konto_url: string; connections: Connection[] } | null>(null);
  const [client, setClient] = useState("claude");
  const [copied, setCopied] = useState("");
  const [busy, setBusy] = useState("");
  const load = () => api.connections().then(setInfo).catch(() => setInfo({ mcp_url: "https://lmu-mail.alexanderfesl.com/mcp", konto_url: "https://lmu-mail.alexanderfesl.com/konto", connections: [] }));
  useEffect(() => { load(); }, []);
  const url = info?.mcp_url || "https://lmu-mail.alexanderfesl.com/mcp";

  function copy(text: string, key: string) {
    navigator.clipboard?.writeText(text).then(() => { setCopied(key); setTimeout(() => setCopied(""), 1800); }).catch(() => {});
  }
  async function revoke(c: Connection) {
    if (!confirm(`Verbindung „${c.label}“ trennen? Der Assistent hat danach keinen Zugriff mehr.`)) return;
    setBusy(c.id);
    try { await api.revokeConnection(c.id); await load(); } finally { setBusy(""); }
  }
  const cl = CLIENTS.find((c) => c.key === client)!;

  return (
    <div className="min-h-dvh">
      <Header me={me} onLogout={onLogout} />
      <main className="mx-auto max-w-5xl px-5 pb-24 pt-10">
        <div className="flex items-start gap-4">
          <span className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-accent-500 to-violet-500 text-white shadow-sm sm:flex"><Bot className="h-6 w-6" /></span>
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">studi. in deinem KI-Assistenten</h1>
            <p className="mt-2 max-w-3xl text-zinc-500">
              Verbinde Claude, ChatGPT, Cursor oder einen eigenen Agenten mit deinem LMU-Zugang. Dann kann dein Assistent direkt im Chat auf
              Postfach, Stundenplan, OC, Moodle, LSF und die ganze Wissensbasis zugreifen – und mehrere Schritte verbinden: Folien lesen,
              daraus lernen, eine Antwort-Mail entwerfen.
            </p>
          </div>
        </div>

        <Card className="mt-8 p-5">
          <div className="text-xs font-semibold uppercase tracking-wide text-zinc-400">Server-Adresse (MCP)</div>
          <div className="mt-2 flex items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded-xl bg-zinc-100 px-3.5 py-2.5 text-sm dark:bg-zinc-800">{url}</code>
            <button onClick={() => copy(url, "url")} className="inline-flex h-10 shrink-0 cursor-pointer items-center gap-1.5 rounded-xl bg-accent-600 px-3.5 text-sm font-semibold text-white transition hover:bg-accent-700">
              {copied === "url" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied === "url" ? "Kopiert" : "Kopieren"}
            </button>
          </div>
          <p className="mt-2 text-xs text-zinc-500">Beim Verbinden meldest du dich mit deiner LMU-Kennung an und legst fest, was der Assistent darf. Kein Passwort im Chat.</p>
        </Card>

        <h2 className="mt-10 text-lg font-semibold">So verbindest du deinen Assistenten</h2>
        <Card className="mt-3 overflow-hidden">
          <div className="flex gap-1 overflow-x-auto border-b border-zinc-100 px-3 pt-3 dark:border-zinc-800">
            {CLIENTS.map((c) => (
              <button key={c.key} onClick={() => setClient(c.key)}
                className={cn("shrink-0 cursor-pointer rounded-t-lg border-b-2 px-3.5 py-2 text-sm font-medium transition",
                  client === c.key ? "border-accent-500 text-accent-700 dark:text-accent-200" : "border-transparent text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200")}>
                {c.name}
              </button>
            ))}
          </div>
          <div className="p-5">
            <ol className="space-y-2.5">
              {cl.steps.map((s, i) => (
                <li key={i} className="flex gap-3 text-sm text-zinc-700 dark:text-zinc-300">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-50 text-xs font-semibold text-accent-700 dark:bg-accent-500/10 dark:text-accent-200">{i + 1}</span>
                  <span className="pt-0.5">{s}</span>
                </li>
              ))}
            </ol>
            {cl.code && (
              <div className="relative mt-3">
                <pre className="overflow-x-auto rounded-xl bg-zinc-900 px-4 py-3 text-[13px] text-zinc-100"><Terminal className="mb-1 h-3.5 w-3.5 text-zinc-500" />{cl.code(url)}</pre>
                <button onClick={() => copy(cl.code!(url), cl.key)} className="absolute right-2 top-2 inline-flex cursor-pointer items-center gap-1 rounded-lg bg-white/10 px-2 py-1 text-xs text-zinc-200 hover:bg-white/20">
                  {copied === cl.key ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} {copied === cl.key ? "Kopiert" : "Kopieren"}
                </button>
              </div>
            )}
          </div>
        </Card>

        <h2 className="mt-10 text-lg font-semibold">Was dein Assistent damit alles kann</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {CAPS.map((c) => (
            <Card key={c.title} className="flex flex-col p-4">
              <div className="mb-2 flex items-center gap-2.5">
                <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", c.tint)}><c.icon className="h-4 w-4" /></span>
                <span className="font-semibold">{c.title}</span>
              </div>
              <p className="flex-1 text-sm text-zinc-600 dark:text-zinc-400">{c.text}</p>
              <p className="mt-3 rounded-lg bg-zinc-50 px-3 py-2 text-[13px] italic text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-300">„{c.ex}“</p>
            </Card>
          ))}
        </div>

        <div className="mt-10 grid gap-4 lg:grid-cols-2">
          <Card className="p-5">
            <h2 className="mb-3 flex items-center gap-2 font-semibold"><ShieldCheck className="h-4 w-4 text-emerald-500" /> Sicherheit & Kontrolle</h2>
            <ul className="space-y-2 text-sm text-zinc-600 dark:text-zinc-400">
              <li>• Du bestimmst pro Verbindung, ob nur gelesen, auch geordnet oder auch gesendet werden darf.</li>
              <li>• Dein Passwort wird nur verschlüsselt gespeichert und nie an den Assistenten gegeben.</li>
              <li>• OC-Kurse bucht der Assistent nur nach Vorschau und deiner ausdrücklichen Bestätigung; endgültiges Löschen von Mails ist nicht möglich.</li>
              <li>• Was der Assistent liest, geht an dessen Anbieter (z. B. Anthropic oder OpenAI) – verbinde nur Dienste, denen du vertraust.</li>
              <li>• Jede Verbindung kannst du hier oder unter „Mein Konto“ jederzeit trennen.</li>
            </ul>
          </Card>
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 font-semibold"><Bot className="h-4 w-4 text-accent-500" /> Deine verbundenen Assistenten</h2>
              <a href={info?.konto_url || "https://lmu-mail.alexanderfesl.com/konto"} target="_blank" rel="noopener" className="inline-flex items-center gap-1 text-xs text-zinc-500 hover:text-accent-600">
                <KeyRound className="h-3.5 w-3.5" /> Mein Konto & API-Schlüssel <ExternalLink className="h-3 w-3" />
              </a>
            </div>
            {!info ? <Loader2 className="h-5 w-5 animate-spin text-zinc-300" /> : info.connections.length === 0 ? (
              <p className="text-sm text-zinc-500">Noch kein Assistent verbunden – leg oben mit Claude oder ChatGPT los.</p>
            ) : (
              <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {info.connections.map((c) => (
                  <li key={c.id} className="flex items-start gap-3 py-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium">{c.label}</div>
                      <div className="text-xs text-zinc-400">{c.kind} · zuletzt genutzt {c.last_used || "noch nie"}</div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {c.scopes.map((s) => <Badge key={s} tone={s === "mail:send" || s === "oc:book" ? "amber" : "neutral"}>{SCOPE_LABEL[s] || s}</Badge>)}
                      </div>
                    </div>
                    <button onClick={() => revoke(c)} disabled={busy === c.id} title="Verbindung trennen"
                      className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-lg px-2 py-1 text-xs text-zinc-500 transition hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-500/10">
                      {busy === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Unplug className="h-3.5 w-3.5" />} Trennen
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <p className="mt-6 flex items-center gap-1.5 text-xs text-zinc-400"><ScrollText className="h-3.5 w-3.5" /> Technisch ist das ein MCP-Server (Model Context Protocol) – das offene Standardformat, über das KI-Assistenten Werkzeuge anbinden.</p>
      </main>
    </div>
  );
}
