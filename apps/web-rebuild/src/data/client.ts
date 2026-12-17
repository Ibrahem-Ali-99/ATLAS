export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** Messages the server tied to a request field, keyed by field name. */
  readonly fieldErrors: Record<string, string>;

  constructor(status: number, code: string, message: string, fieldErrors: Record<string, string> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
  }
}

type ErrorDetail = { loc?: unknown[]; message?: string; msg?: string };
type ErrorEnvelope = { error?: { code?: string; message?: string; details?: ErrorDetail[] } };

export function fieldErrorsFrom(details: ErrorDetail[] | undefined): Record<string, string> {
  const result: Record<string, string> = {};
  for (const detail of details ?? []) {
    const field = Array.isArray(detail.loc) ? detail.loc[detail.loc.length - 1] : undefined;
    const message = detail.message ?? detail.msg;
    if (typeof field === "string" && message && !(field in result)) result[field] = message;
  }
  return result;
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1") {
    const { showcaseApiFetch } = await import("@/showcase/transport.ts");
    return showcaseApiFetch<T>(path, init);
  }
  const headers = new Headers(init.headers);
  const formData = typeof FormData !== "undefined" && init.body instanceof FormData;
  if (init.body !== undefined && !formData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const method = (init.method ?? "GET").toUpperCase();
  if (csrfToken && method !== "GET" && method !== "HEAD") {
    headers.set("X-CSRF-Token", csrfToken);
  }

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, credentials: "include", cache: "no-store" });
  } catch {
    throw new ApiError(0, "network_error", "The API is unreachable. Start the backend and try again.");
  }

  if (response.status === 204) return undefined as T;
  const body = await response.text();
  let payload: (T & ErrorEnvelope) | null = null;
  if (body.trim()) {
    try {
      payload = JSON.parse(body) as (T & ErrorEnvelope);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      payload?.error?.code ?? "request_failed",
      payload?.error?.message ?? "Request failed",
      fieldErrorsFrom(payload?.error?.details),
    );
  }
  if (!body.trim()) {
    throw new ApiError(response.status, "invalid_response", "The API returned an unreadable response.");
  }
  return payload as T;
}

export async function apiStream<T>(
  path: string,
  body: unknown,
  onToken: (text: string) => void,
  onPhase?: (phase: string) => void,
  signal?: AbortSignal,
): Promise<T> {
  if (process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1") {
    const { showcaseApiStream } = await import("@/showcase/transport.ts");
    return showcaseApiStream<T>(path, body, onToken, onPhase);
  }
  const headers = new Headers({
    Accept: "text/event-stream",
    "Content-Type": "application/json",
  });
  if (csrfToken) headers.set("X-CSRF-Token", csrfToken);

  let response: Response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      credentials: "include",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError(0, "cancelled", "Stopped before the answer was saved.");
    }
    throw new ApiError(0, "network_error", "The API is unreachable. Start the backend and try again.");
  }

  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as ErrorEnvelope | null;
    throw new ApiError(
      response.status,
      payload?.error?.code ?? "request_failed",
      payload?.error?.message ?? "Request failed",
    );
  }
  if (!response.body) {
    throw new ApiError(502, "invalid_response", "The assistant stream did not start.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: T | null = null;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const name = /^event: (.+)$/m.exec(frame)?.[1];
        const data = /^data: (.*)$/m.exec(frame)?.[1];
        if (!name || data === undefined) continue;
        if (name === "token") {
          const payload = JSON.parse(data) as { text?: unknown };
          if (typeof payload.text === "string") onToken(payload.text);
        } else if (name === "phase") {
          const payload = JSON.parse(data) as { phase?: unknown };
          if (typeof payload.phase === "string") onPhase?.(payload.phase);
        } else if (name === "done") {
          result = JSON.parse(data) as T;
        } else if (name === "error") {
          const payload = JSON.parse(data) as { code?: unknown; message?: unknown };
          throw new ApiError(
            502,
            typeof payload.code === "string" ? payload.code : "llm_failed",
            typeof payload.message === "string" ? payload.message : "The assistant failed.",
          );
        }
      }
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      if (result) return result;
      throw new ApiError(0, "cancelled", "Stopped before the answer was saved.");
    }
    throw error;
  }
  if (result === null) {
    throw new ApiError(502, "invalid_response", "The assistant stream ended without a reply.");
  }
  return result;
}
