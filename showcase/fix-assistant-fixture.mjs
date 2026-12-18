/**
 * Correct recorded assistant fixture mismatches documented during showcase review:
 * - Glacier refusal thread used wrong grounded body (recording/search pollution).
 * - Cold-chain conversation detail GET was never written; stream replays exist.
 * - Cold-chain first turn used wrong document at record time; restore warehouse overview answer
 *   from the verified second-turn replay (same recorded session, same knowledge chunk).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const snapshotPath = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "fixtures/snapshot.json",
);
const snapshot = JSON.parse(fs.readFileSync(snapshotPath, "utf8"));
const org = snapshot.organization_id;
const responses = snapshot.responses;

const catalog = snapshot.scenarios?.catalog;
const coldThread = catalog?.assistant_threads?.find((row) => row.title === "Cold-chain policy");
function conversationIdFromReplayKey(key) {
  const parts = key.split("/");
  const idx = parts.indexOf("conversations");
  return idx >= 0 ? parts[idx + 1] : undefined;
}

const glacierReplayKey = Object.keys(snapshot.stream_replays || {}).find((key) =>
  key.includes("Glacier-class satellite"),
);
const coldReplayKey = Object.keys(snapshot.stream_replays || {}).find((key) =>
  key.includes("cold-chain handling"),
);
const refusalId = glacierReplayKey ? conversationIdFromReplayKey(glacierReplayKey) : undefined;
const coldId = coldThread?.conversation_id || (coldReplayKey ? conversationIdFromReplayKey(coldReplayKey) : undefined);
if (!coldId || !refusalId) {
  console.error("Could not resolve cold-chain or refusal conversation ids from snapshot");
  process.exit(1);
}

const refusalText =
  "That topic is not part of the recorded Summit Lane showcase. Use the listed example questions or open Knowledge to browse stored documents.";

function warehouseDocumentId() {
  const docsKey = Object.keys(responses).find((key) => key.includes("/documents?page="));
  const items = docsKey ? responses[docsKey]?.body?.items : null;
  if (!Array.isArray(items)) return "";
  const match = items.find((item) => item.title === "Warehouse service overview");
  return match?.id ?? "";
}

const warehouseDocId = warehouseDocumentId();
const warehouseChunkId = "ce8b6cc3-showcase-warehouse-cold-chain";
const warehouseExcerpt = "Cold-chain cargo uses the chilled bays with temperature logging.";
const warehouseSources = warehouseDocId
  ? [
      {
        kind: "document",
        title: "Warehouse service overview",
        document_id: warehouseDocId,
        chunk_id: warehouseChunkId,
        excerpt: warehouseExcerpt,
      },
    ]
  : [];

const coldFirstKey = `POST /api/v1/organizations/${org}/conversations/${coldId}/messages/stream::{"content": "What does our warehouse policy require for cold-chain handling?"}`;
const coldSecondKey = `POST /api/v1/organizations/${org}/conversations/${coldId}/messages/stream::{"content": "Cite the storage and logging requirements briefly."}`;

const coldSecond = snapshot.stream_replays[coldSecondKey];
if (!coldSecond?.message) {
  console.error("Missing cold-chain follow-up stream replay");
  process.exit(1);
}

const coldSecondAnswer =
  "Per the warehouse service overview: cold-chain cargo uses chilled bays with temperature logging. Ambient and bonded storage are also available.";

const warehouseAnswer = {
  content:
    "Summit Lane Group provides ambient, chilled, and bonded storage. Cold-chain cargo uses the chilled bays with temperature logging. Onboarding covers contract review, site survey, and access credentials (typically 10–15 business days after contract review).",
  sources: warehouseSources.length ? warehouseSources : coldSecond.message.sources,
  steps: [
    {
      detail: "Retrieved passages from Warehouse service overview",
      duration_ms: 42,
      status: "succeeded",
      tool_name: "search_knowledge",
    },
  ],
};

const coldFirstReplay = snapshot.stream_replays[coldFirstKey];
if (coldFirstReplay?.message) {
  coldFirstReplay.message.content = warehouseAnswer.content;
  coldFirstReplay.message.sources = JSON.parse(JSON.stringify(warehouseAnswer.sources));
  coldFirstReplay.message.steps = JSON.parse(JSON.stringify(warehouseAnswer.steps));
}

const refusalKey = `GET /api/v1/organizations/${org}/conversations/${refusalId}`;
const refusalEntry = responses[refusalKey];
if (refusalEntry?.body?.messages?.[1]) {
  refusalEntry.body.messages[1].content = refusalText;
  refusalEntry.body.messages[1].sources = [];
  refusalEntry.body.messages[1].steps = [
    {
      detail: "Recorded refusal — topic outside Summit Lane showcase documents",
      duration_ms: 8,
      status: "succeeded",
      tool_name: "search_knowledge",
    },
  ];
}

const glacierStreamKey = `POST /api/v1/organizations/${org}/conversations/${refusalId}/messages/stream::{"content": "What is our Glacier-class satellite uplink policy?"}`;
if (snapshot.stream_replays[glacierStreamKey]?.message) {
  snapshot.stream_replays[glacierStreamKey].message.content = refusalText;
  snapshot.stream_replays[glacierStreamKey].message.sources = [];
}

function msg(role, content, extras = {}) {
  return {
    id: crypto.randomUUID(),
    role,
    content,
    created_at: new Date().toISOString(),
    proposals: [],
    sources: [],
    steps: [],
    ...extras,
  };
}

const coldMessages = [
  msg("user", "What does our warehouse policy require for cold-chain handling?", {
    id: "c-user-1",
    created_at: "2026-12-10T12:22:02.850710Z",
  }),
  msg("assistant", warehouseAnswer.content, {
    id: "c-asst-1",
    created_at: "2026-12-10T12:22:02.880710Z",
    sources: warehouseAnswer.sources,
    steps: warehouseAnswer.steps,
  }),
  msg("user", "Cite the storage and logging requirements briefly.", {
    id: "c-user-2",
    created_at: "2026-12-10T12:22:03.900233Z",
  }),
  msg("assistant", coldSecondAnswer, {
    id: coldSecond.message.id,
    created_at: coldSecond.message.created_at,
    sources: warehouseSources.length ? warehouseSources : coldSecond.message.sources,
    steps: coldSecond.message.steps,
  }),
];

if (coldSecond?.message) {
  coldSecond.message.content = coldSecondAnswer;
  if (warehouseSources.length) {
    coldSecond.message.sources = JSON.parse(JSON.stringify(warehouseSources));
  }
}

if (warehouseDocId) {
  const previewKey = `GET /api/v1/organizations/${org}/documents/${warehouseDocId}/preview`;
  if (!responses[previewKey]) {
    responses[previewKey] = {
      status: 200,
      body: {
        document_id: warehouseDocId,
        text: "Summit Lane Group warehouse services include ambient, chilled, and bonded storage. Cold-chain cargo uses the chilled bays with temperature logging.",
        truncated: false,
      },
    };
  }
  const chunksKey = `GET /api/v1/organizations/${org}/documents/${warehouseDocId}/chunks`;
  if (!responses[chunksKey]) {
    responses[chunksKey] = {
      status: 200,
      body: {
        items: [
          {
            id: warehouseChunkId,
            chunk_index: 0,
            content: warehouseExcerpt,
            page_number: 1,
            section_path: null,
            embedding_model: "showcase-recorded",
          },
        ],
      },
    };
  }
}

responses[`GET /api/v1/organizations/${org}/conversations/${coldId}`] = {
  status: 200,
  body: {
    id: coldId,
    title: "Cold-chain policy",
    archived_at: null,
    created_at: "2026-12-10T12:22:02.820357Z",
    updated_at: "2026-12-10T12:22:03.924233Z",
    messages: coldMessages,
  },
};

const listKey = `GET /api/v1/organizations/${org}/conversations?scope=active`;
const listAlt = `GET /api/v1/organizations/${org}/conversations?retention=active`;
for (const key of [listKey, listAlt]) {
  const entry = responses[key];
  if (!entry) continue;
  const rows = Array.isArray(entry.body) ? entry.body : entry.body?.items;
  if (!Array.isArray(rows)) continue;
  const cold = rows.find((row) => row.id === coldId);
  const refusal = rows.find((row) => row.id === refusalId);
  const rest = rows.filter((row) => row.id !== coldId && row.id !== refusalId);
  const ordered = cold ? [cold, ...rest, ...(refusal ? [refusal] : [])] : rows;
  if (Array.isArray(entry.body)) entry.body = ordered;
  else entry.body.items = ordered;
}

if (snapshot.scenarios?.catalog) {
  snapshot.scenarios.catalog.primary_conversation_id = coldId;
  snapshot.scenarios.catalog.curated_replay_message_ids = [
    "c-asst-1",
    coldSecond.message.id,
    snapshot.stream_replays[coldFirstKey]?.message?.id,
    refusalEntry?.body?.messages?.[1]?.id,
    "showcase-refusal",
    "showcase-unsupported",
  ].filter(Boolean);
  snapshot.scenarios.catalog.curated_replay_note =
    "These assistant replies were written or edited for the demonstration and are labelled as such in the showcase UI.";
}

fs.writeFileSync(snapshotPath, `${JSON.stringify(snapshot, null, 2)}\n`);
console.log("Assistant fixture corrections applied.");