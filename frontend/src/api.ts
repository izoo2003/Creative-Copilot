export type UploadStatus = {
  document_id: string;
  filename: string;
  status: string;
  stage: string | null;
  progress: number | null;
  error: string | null;
  page_count: number | null;
  chunk_count: number | null;
  embed_tokens?: number;
  embed_cost_usd?: number;
};

export type Citation = {
  cite_id: string;
  document_name?: string | null;
  page_start?: number | null;
  page_end?: number | null;
  section_title?: string | null;
  snippet?: string | null;
  text?: string | null;
};

export type EvidenceStep = {
  tool: string;
  arguments?: Record<string, unknown>;
  period?: { kind?: string | null; start?: string | null; end?: string | null } | null;
  sql?: string | null;
  rows?: Record<string, unknown>[];
  query?: string | null;
  abstained?: boolean;
  message?: string | null;
  passages?: Citation[];
  error?: string | null;
};

export type Evidence = {
  steps: EvidenceStep[];
  unmatched_numbers: string[];
};

export type ModelCall = {
  node: string;
  model: string;
  kind: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  cost_usd: number;
};

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  cost_usd: number | null;
};

export type ChatReply = {
  answer: string;
  citations: Citation[];
  tools_used: string[];
  sql: string[];
  trace_id: string | null;
  usage: Usage;
  evidence?: Evidence;
  calls?: ModelCall[];
};

export type HistoryMessage = {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  tools_used?: string[];
  sql?: string[];
  trace_id?: string | null;
  evidence?: Evidence;
  calls?: ModelCall[];
};

const configured = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
const base =
  configured ||
  (typeof window !== "undefined" && window.location.hostname.endsWith(".vercel.app")
    ? "https://creative-copilot.up.railway.app"
    : "");

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function apiUrl(path: string): string {
  return `${base}${path}`;
}

const VISITOR_KEY = "copilot.visitor";

function visitorToken(): string | null {
  try {
    return localStorage.getItem(VISITOR_KEY);
  } catch {
    return null;
  }
}

function rememberVisitor(response: Response) {
  const token = response.headers.get("x-copilot-visitor");
  if (!token) return;
  try {
    localStorage.setItem(VISITOR_KEY, token);
  } catch {
    // Storage can be blocked. A same-site cookie still applies.
  }
}

function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = visitorToken();
  if (token) headers.set("x-copilot-visitor", token);
  return fetch(apiUrl(path), { ...init, headers, credentials: "include" }).then((response) => {
    rememberVisitor(response);
    return response;
  });
}

export function traceUrl(traceId: string): string {
  const phoenix = (import.meta.env.VITE_PHOENIX_UI_URL ?? "http://localhost:6006").replace(/\/$/, "");
  return `${phoenix}/redirects/traces/${traceId}`;
}

export type AdRow = {
  ad_id: string;
  ad_name: string;
  campaign: string;
  format: string;
  duration_s: number | null;
  hook: string;
  cta: string;
  launched_on: string;
  spend: number;
  impressions: number;
  clicks: number;
  purchases: number;
  revenue: number;
  roas: number | null;
  ctr: number | null;
  cost_per_purchase: number | null;
  cvr: number | null;
};

export async function listAds(): Promise<AdRow[]> {
  const body: { ads: AdRow[] } = await readJson(await apiFetch("/api/ads"));
  return body.ads;
}

export async function listUploads(): Promise<UploadStatus[]> {
  return readJson(await apiFetch("/api/uploads"));
}

export async function uploadFile(
  file: File,
  conversationId: string | null,
): Promise<{ document_id: string; status: string }> {
  const body = new FormData();
  body.append("file", file);
  if (conversationId) body.append("conversation_id", conversationId);
  return readJson(
    await apiFetch("/api/uploads", {
      method: "POST",
      body,
    }),
  );
}

export type Conversation = {
  id: string;
  title: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export async function listConversations(): Promise<Conversation[]> {
  return readJson(await apiFetch("/api/conversations"));
}

export async function createConversation(): Promise<string> {
  const created: { id: string } = await readJson(
    await apiFetch("/api/conversations", { method: "POST" }),
  );
  return created.id;
}

export async function deleteConversation(conversationId: string): Promise<void> {
  const response = await apiFetch(`/api/conversations/${conversationId}`, { method: "DELETE" });
  if (!response.ok) await readJson(response);
}

export async function getMessages(conversationId: string): Promise<HistoryMessage[]> {
  const body: { messages: HistoryMessage[] } = await readJson(
    await apiFetch(`/api/conversations/${conversationId}/messages`),
  );
  return body.messages;
}

export async function sendMessage(conversationId: string, message: string): Promise<ChatReply> {
  return readJson(
    await apiFetch(`/api/conversations/${conversationId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    }),
  );
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let message = response.statusText;
    try {
      const body = await response.json();
      if (body?.error?.message) message = body.error.message;
    } catch {
      // The body was not JSON. The status text is enough.
    }
    throw new ApiError(response.status, message);
  }
  return response.json() as Promise<T>;
}
