export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const RETRY = [1500, 3000, 5000, 8000];   // kurze Ausfaelle (Neustart beim Einspielen) still ueberbruecken

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  let r: Response | null = null;
  const canRetry = !init.method || init.method === "GET";
  for (let attempt = 0; ; attempt++) {
    try {
      r = await fetch(path, {
        ...init,
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Studi": "1", ...(init.headers || {}) },
      });
      if (!(canRetry && [502, 503, 504].includes(r.status) && attempt < RETRY.length)) break;
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      if (!(canRetry && attempt < RETRY.length)) throw new ApiError(0, "Keine Verbindung zum Server. Bitte Internetverbindung prüfen.");
    }
    await sleep(RETRY[attempt]);
  }
  if (!r) throw new ApiError(0, "Keine Verbindung zum Server.");
  if ([502, 503, 504].includes(r.status)) throw new ApiError(r.status, "studi. wird gerade aktualisiert – bitte in einer Minute nochmal versuchen.");
  let data: unknown = null;
  try {
    data = await r.json();
  } catch {
    /* leer */
  }
  if (!r.ok) {
    const msg = (data as { error?: string } | null)?.error;
    if (r.status === 401) window.dispatchEvent(new Event("studi:logout"));
    throw new ApiError(r.status, msg || (r.status === 429 ? "Zu viele Anfragen – bitte kurz warten." : `Fehler ${r.status}`));
  }
  return data as T;
}

export type AiStatus = { available: boolean; enabled: boolean; consent: boolean; personal: boolean; used_today: number; limit: number };
export type SourcesStatus = { telegram: boolean; telegram_linked: boolean; altfragen: boolean; oc: boolean; lsf: boolean };
export type Me = { email: string; name: string; oc_access: boolean; ai: AiStatus; sources?: SourcesStatus; admin?: boolean };

export type WissenHit = {
  source: string; // "Web (oeffentlich)" | "OC (intern)" | "Moodle" | "Altfragen"
  collection: string;
  scope: string;
  title: string;
  url: string;
  snippet: string;
  type: string;
  document_date: string | null;
  last_checked: string | null;
  live_check?: string;
  shared?: boolean;
  display_title?: string;
  open_url?: string;
  downloadable?: boolean;
  possibly_outdated?: string;
  upcoming_dates?: string[];
};

export type AiAction = { type: "ansehen" | "herunterladen" | "lernen" | "quiz" | "zusammenfassen" | "altfragen" | "oeffnen" | "quellen" | "lsf_bericht"; label: string; url?: string; title?: string; external?: boolean; topic?: string; scope?: string; report?: string };
export type AiActions = { actions: AiAction[]; followups: string[] };
export type LearnResult = {
  titel?: string; url: string; mode: string; cached: boolean;
  karten?: { vorne: string; hinten: string }[];
  fragen?: { frage: string; antworten: string[]; richtig: number; erklaerung?: string }[];
  kernaussagen?: string[]; abschnitte?: { ueberschrift: string; punkte: string[] }[];
};
export type TimelineItem = { date: string; text: string; url: string; title: string; source: string };
export type AiSource = { n: number; title: string; url: string; source: string; scope: string; outdated: string | null; external?: boolean; mail?: { folder: string; uid: number } | null };

export type Altfrage = {
  subject: string | null;
  topic: string | null;
  exam: string | null;
  question: string;
  options: string[];
  correct: string[] | string | null;
  id: string;
};

export type TgHit = { source: string; chat: string; chat_id: number; message_id: number; date: string; from?: string; text: string; media?: string };
export type MailHit = { uid: number; folder?: string; date: string; from: string; subject: string; unread: boolean; probably_has_attachments?: boolean };

export type BestPassage = { url: string; title: string; source: string; text: string; similarity: number; last_checked?: string | null };

export type SearchResult = {
  query: string;
  wissen?: WissenHit[];
  altfragen?: Altfrage[];
  telegram?: TgHit[];
  mail?: MailHit[];
  notes?: string[];
  best_passage?: BestPassage;
  terms?: string[];
  timeline?: TimelineItem[];
};

export type DocResult = {
  url: string; title: string; collection: string; type: string; scope: string;
  document_date: string | null; live_check: string; as_of: string;
  text?: string; text_truncated?: boolean;
};

export type MailMessage = {
  uid: number; folder: string; subject: string; from: string; to: string; cc?: string | null; date: string;
  body: string; body_format: string; attachments: { filename: string; size_kb?: number; content_type?: string }[];
};

export type SyncStatus = {
  web: { state: string; documents: number; sources: number; last_update: string | null };
  oc: { state: string; info_pages: number; last_update: string | null; calendar_events: number | null; calendar_last_fetch: string | null; vpn_valid_until: string | null };
  moodle: { state: string; courses?: number; indexed?: number; shared_open_courses?: number; last_update?: string | null; detail?: string };
  telegram: { state: string; account?: string; groups?: string[] };
  altfragen: { state: string; questions: number; subjects: number };
  mail: { state: string; address: string };
  lsf: { state: string; last_check: string | null; programs: string[] };
  drive: { state: string; files: number; last_update: string | null };
};

export type OvEvent = { date: string; weekday?: string; start?: string; end?: string; title: string; location?: string; status?: string };
export type OvFrist = { titel: string; date: string; days_left: number; text: string; url: string; source_title: string; scope: string };
export type OvExam = { date: string; days_left: number; start?: string; title: string; location?: string };
export type OvMoodle = { name: string; course?: string; type?: string; time?: string; url?: string };
export type OvNews = { title: string; course: string; date: string; url: string; snippet: string };
export type Overview = {
  today: string;
  stage: { key: string | null; label: string | null; source: "gewählt" | "erkannt" | null; detected: string | null; detected_label: string | null; evidence: string[] };
  stages: { key: string; label: string }[];
  next: OvEvent[]; exams: OvExam[]; moodle: OvMoodle[]; fristen: OvFrist[]; news: OvNews[];
  links: { titel: string; url: string }[]; notes: string[]; generated: string;
};
export type Connection = { id: string; label: string; kind: string; scopes: string[]; created: string | null; last_used: string | null; expires: string | null };
export type FeatureRequest = { id: number; ts: number; title: string; body: string; status: string; answer: string | null; mine: number; votes: number; voted: number };
export type AdminStats = {
  users_total: number; users_web_7d: number; searches_today: number; searches_7d: number;
  top_queries: { query: string; n: number }[]; zero_hits: { query: string; n: number }[];
  feedback: { ts: number; kind: string; query: string; rating: number; comment: string }[];
  feedback_counts: { rating: number; n: number }[];
  ai_cost: { day: string; answers: number; usd: number }[]; ai_cost_total_30d: number;
  requests: FeatureRequest[];
};

export const api = {
  me: () => req<Me>("/api/web/me"),
  login: (email: string, password: string) =>
    req<{ ok: boolean; email: string }>("/api/web/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => req<{ ok: boolean }>("/api/web/logout", { method: "POST" }),
  search: (q: string, sources: string, signal?: AbortSignal) =>
    req<SearchResult>(`/api/web/search?${new URLSearchParams({ q, sources, limit: "10" })}`, { signal }),
  doc: (url: string) => req<DocResult>(`/api/web/doc?${new URLSearchParams({ url })}`),
  mail: (folder: string, uid: number) => req<MailMessage>(`/api/web/mail?${new URLSearchParams({ folder, uid: String(uid) })}`),
  sync: () => req<SyncStatus>("/api/web/sync"),
  refresh: (source: string) =>
    req<{ ok: boolean; notes: string[] }>("/api/web/sync/refresh", { method: "POST", body: JSON.stringify({ source }) }),
  telegramLink: () => req<{ url: string; valid_minutes: number }>("/api/web/telegram/link", { method: "POST" }),
  aiPersonal: (personal: boolean) =>
    req<{ ok: boolean; ai: AiStatus }>("/api/web/ai/settings", { method: "POST", body: JSON.stringify({ personal }) }),
  aiSettings: (enabled: boolean) =>
    req<{ ok: boolean; ai: AiStatus }>("/api/web/ai/settings", { method: "POST", body: JSON.stringify({ enabled }) }),
  fileUrl: (url: string) => `/api/web/file?${new URLSearchParams({ url })}`,
  lsfReportUrl: (name: string) => `/api/web/lsf/report?${new URLSearchParams({ name })}`,
  zipUrl: (urls: string[]) => `/api/web/files.zip?${new URLSearchParams(urls.map((u) => ["url", u]))}`,
  learn: (url: string, mode: string) => req<LearnResult>(`/api/web/learn?${new URLSearchParams({ url, mode })}`),
  overview: (refresh = false) => req<Overview>(`/api/web/overview${refresh ? "?refresh=1" : ""}`),
  setStage: (stage: string) => req<{ ok: boolean }>("/api/web/stage", { method: "POST", body: JSON.stringify({ stage }) }),
  feedback: (f: { kind: string; query: string; rating: number; comment?: string; ref?: string }) =>
    req<{ ok: boolean }>("/api/web/feedback", { method: "POST", body: JSON.stringify(f) }),
  requests: () => req<{ requests: FeatureRequest[] }>("/api/web/requests"),
  addRequest: (title: string, body: string) =>
    req<{ ok: boolean; id: number }>("/api/web/requests", { method: "POST", body: JSON.stringify({ title, body }) }),
  vote: (id: number) => req<{ ok: boolean; voted: boolean }>("/api/web/requests/vote", { method: "POST", body: JSON.stringify({ id }) }),
  admin: () => req<AdminStats>("/api/web/admin"),
  connections: () => req<{ mcp_url: string; konto_url: string; connections: Connection[] }>("/api/web/connections"),
  revokeConnection: (id: string) => req<{ ok: boolean }>("/api/web/connections/revoke", { method: "POST", body: JSON.stringify({ id }) }),
  adminRequest: (id: number, status: string, answer: string) =>
    req<{ ok: boolean }>("/api/web/admin/request", { method: "POST", body: JSON.stringify({ id, status, answer }) }),
  attachmentUrl: (folder: string, uid: number, index: number) =>
    `/api/web/mail/attachment?${new URLSearchParams({ folder, uid: String(uid), index: String(index) })}`,
};

/** KI-Antwort als Datenstrom (Server-Sent Events ueber fetch, damit Fehlercodes lesbar sind). */
export async function streamAnswer(
  q: string,
  on: { sources: (s: AiSource[]) => void; source: (s: AiSource) => void; searching: () => void; actions: (a: AiActions) => void; tool?: (label: string, name: string) => void; toolDone?: (name: string, summary: string) => void; delta: (t: string) => void; done: (d: { cached?: boolean; empty?: boolean }) => void; fail: (msg: string, status?: number) => void },
  signal: AbortSignal,
  history?: { q: string; a: string }[],
  deep = false,
) {
  let r: Response | null = null;
  for (let attempt = 0; attempt <= 3; attempt++) {
    try {
      r = history?.length
        ? await fetch("/api/web/answer", { method: "POST", credentials: "same-origin", signal,
          headers: { "X-Studi": "1", "Content-Type": "application/json" }, body: JSON.stringify({ q, history, deep }) })
        : await fetch(`/api/web/answer?${new URLSearchParams(deep ? { q, deep: "1" } : { q })}`, { credentials: "same-origin", headers: { "X-Studi": "1" }, signal });
      if (![502, 503, 504].includes(r.status) || r.headers.get("content-type")?.includes("json")) break;
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      if (attempt === 3) { on.fail("Keine Verbindung."); return; }
    }
    await sleep(RETRY[attempt]);
  }
  if (!r) { on.fail("Keine Verbindung."); return; }
  if ([502, 504].includes(r.status)) { on.fail("studi. wird gerade aktualisiert – gleich nochmal versuchen."); return; }
  if (!r.ok || !r.body) {
    let msg = `Fehler ${r.status}`;
    try { msg = (await r.json()).error || msg; } catch { /* leer */ }
    on.fail(msg, r.status);
    return;
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i: number;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, i);
        buf = buf.slice(i + 2);
        const ev = block.match(/^event: (.+)$/m)?.[1];
        const data = block.match(/^data: (.*)$/m)?.[1];
        if (!ev || data === undefined) continue;
        const d = JSON.parse(data);
        if (ev === "sources") on.sources(d);
        else if (ev === "source") on.source(d);
        else if (ev === "searching") on.searching();
        else if (ev === "actions") on.actions(d);
        else if (ev === "tool") on.tool?.(d.label, d.name);
        else if (ev === "tool_done") on.toolDone?.(d.name, d.summary);
        else if (ev === "delta") on.delta(d.text);
        else if (ev === "done") on.done(d);
        else if (ev === "fail") on.fail(d.error);
      }
    }
  } catch (e) {
    if ((e as Error).name !== "AbortError") on.fail("Verbindung unterbrochen.");
  }
}
