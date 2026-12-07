export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, {
      ...init,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Studi": "1", ...(init.headers || {}) },
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "Keine Verbindung zum Server. Bitte Internetverbindung prüfen.");
  }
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

export type Me = { email: string; name: string; oc_access: boolean };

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
};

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
};
