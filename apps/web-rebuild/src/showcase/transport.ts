import { ApiError } from "@/data/client.ts";
import { recordShowcaseMiss } from "./diagnostics.ts";
import { resolveShowcaseGet } from "./fixture-resolve.ts";
import { loadShowcaseSnapshot } from "./loader.ts";
import { getShowcaseState, requestKey } from "./state.ts";

export async function showcaseApiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const snapshot = await loadShowcaseSnapshot();
  const state = getShowcaseState(snapshot);
  const method = (init.method ?? "GET").toUpperCase();
  const bodyText =
    typeof init.body === "string"
      ? init.body
      : init.body
        ? JSON.stringify(init.body)
        : undefined;

  let entry =
    method === "GET" || method === "HEAD"
      ? resolveShowcaseGet(state.allResponses(), method, path)
      : state.applyMutation(method, path, bodyText);

  if (!entry && path === "/api/v1/auth/me") {
    entry = { status: 200, body: snapshot.session };
  }
  if (!entry && path === "/api/v1/demo/sessions" && method === "POST") {
    entry = { status: 403, body: { error: { code: "showcase_static", message: "Use Open interactive showcase." } } };
  }
  if (
    !entry &&
    (method === "GET" || method === "HEAD") &&
    /\/leads\/[^/]+\/interactions$/.test(path.split("?")[0] ?? "")
  ) {
    entry = { status: 200, body: [] };
  }

  if (!entry) {
    const key = requestKey(method, path);
    recordShowcaseMiss(key);
    throw new ApiError(404, "showcase_miss", "That request is not part of this demonstration.");
  }
  if (entry.status >= 400) {
    const envelope = entry.body as { error?: { code?: string; message?: string } };
    throw new ApiError(
      entry.status,
      envelope.error?.code ?? "showcase_error",
      envelope.error?.message ?? "Showcase request failed.",
    );
  }
  return entry.body as T;
}

export async function showcaseApiStream<T>(
  path: string,
  body: unknown,
  onToken: (text: string) => void,
  onPhase?: (phase: string) => void,
): Promise<T> {
  const snapshot = await loadShowcaseSnapshot();
  const state = getShowcaseState(snapshot);
  const key = `${requestKey("POST", path)}::${JSON.stringify(body)}`;
  const replay = snapshot.stream_replays[key] as T | undefined;
  const catalog = snapshot.scenarios.catalog?.visitor_examples ?? [];
  const content = typeof body === "object" && body !== null && "content" in body
    ? String((body as { content: string }).content)
    : "";
  const unsupported = catalog.find(
    (item) => item.kind === "unsupported" && item.prompt === content,
  );
  if (!replay && unsupported?.response) {
    onPhase?.("checking");
    onToken(unsupported.response.slice(0, 48));
    const simulated = {
      conversation_id: "showcase",
      document_search: { mode: "showcase", hit_count: 0 },
      message: {
        id: "showcase-refusal",
        role: "assistant",
        content: unsupported.response,
        sources: [],
        proposals: [],
        steps: [{ label: "Assistant", status: "completed", detail: "Demonstration response" }],
      },
    } as T;
    return simulated;
  }
  if (replay) {
    onPhase?.("checking");
    const text = JSON.stringify(replay);
    onToken(text.slice(0, Math.min(40, text.length)));
    return replay;
  }
  state.note(`Question outside the guided demo examples.`);
  recordShowcaseMiss(key);
  onPhase?.("checking");
  const examples = catalog
    .filter((item) => item.kind === "recorded")
    .slice(0, 3)
    .map((item) => `“${item.prompt}”`)
    .join(", ");
  const simulated = {
    conversation_id: "showcase",
    document_search: { mode: "showcase", hit_count: 0 },
    message: {
      id: "showcase-unsupported",
      role: "assistant",
      content:
        `This demo workspace includes a guided set of assistant examples. ` +
        `Try one of the suggestions on this page${examples ? `: ${examples}.` : "."} ` +
        `Self-host ATLAS or run it locally for free-form assistant questions.`,
      sources: [],
      proposals: [],
      steps: [],
    },
  } as T;
  return simulated;
}