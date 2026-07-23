import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  ApiClient,
  type AnalysisSseEvent,
  type AnswerDocument,
  type AttributionGraphSnapshot,
  renderAnswerDocument,
} from "./client";
import { parseAnalysisSseFrames } from "./client";

const config = {
  apiUrl: "https://api.example.test",
  token: "cli-token",
  configPath: "/tmp/vestry-cli-test-config.json"
};

const getHeader = (headers: HeadersInit | undefined, name: string): string | null => {
  if (!headers) {
    return null;
  }
  if (headers instanceof Headers) {
    return headers.get(name);
  }
  if (Array.isArray(headers)) {
    const match = headers.find(([key]) => key.toLowerCase() === name.toLowerCase());
    return match?.[1] ?? null;
  }
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === name.toLowerCase()) {
      return String(value);
    }
  }
  return null;
};

const fetchHeadersFromCall = (input: RequestInfo | URL, init?: RequestInit): HeadersInit | undefined => {
  if (init?.headers) {
    return init.headers;
  }
  if (input instanceof Request) {
    return input.headers;
  }
  return undefined;
};

const document: AnswerDocument = {
  schema_version: 1,
  document_id: "doc_run_123",
  revision: 1,
  visibility: "user",
  blocks: [
    {
      type: "heading",
      block_id: "block_heading",
      level: 1,
      inlines: [
        {
          type: "text",
          node_id: "node_heading",
          text: "Final",
          marks: [],
        },
      ],
    },
    {
      type: "paragraph",
      block_id: "block_answer",
      inlines: [
        {
          type: "text",
          node_id: "node_answer",
          text: "Stable runway",
          marks: [],
        },
      ],
    },
  ],
  plain_text: "Final\n\nStable runway",
  digest: "a".repeat(64),
};

const attribution: AttributionGraphSnapshot = {
  schema_version: 1,
  graph_id: "graph_run_123",
  run_id: "run_123",
  session_id: "session-1",
  document_id: document.document_id,
  revision: document.revision,
  sources: [],
  evidence: [],
  evidence_spans: [],
  claims: [],
  answer_spans: [],
  edges: [],
  assessments: [],
  formulas: [],
  issues: [],
  metrics: [],
  graph_hash: "b".repeat(64),
};

const buildAnswerDocumentEvent = (): AnalysisSseEvent => ({
  event: "answer_document",
  data: {
    event: "answer_document",
    run_id: "run_123",
    sequence: 1,
    node: "finalize",
    document,
    attribution,
  },
});

const buildRunCompletedEvent = (): AnalysisSseEvent => ({
  event: "run_completed",
  data: {
    event: "run_completed",
    run_id: "run_123",
    sequence: 2,
    node: null,
    output: {
      document,
      attribution,
      artifacts: [],
      usage: {
        input_tokens: 10,
        cached_input_tokens: 0,
        output_tokens: 20,
        reasoning_tokens: 3,
      },
      duration_ms: 1200,
      provider_model: "test-model",
    },
  },
});

const buildRunFailedEvent = (message: string): AnalysisSseEvent => ({
  event: "run_failed",
  data: {
    event: "run_failed",
    run_id: "run_123",
    sequence: 2,
    node: "synthesis",
    error: {
      code: "SYNTHESIS_FAILED",
      message,
      retryable: false,
      details: {
        phase: "synthesis"
      }
    }
  }
});

const buildArtifactEvent = (): AnalysisSseEvent => ({
  event: "artifact",
  data: {
    event: "artifact",
    run_id: "run_123",
    sequence: 2,
    node: "tool_execution",
    artifact: {
      artifact_id: "artifact_1",
      kind: "json",
      title: "Selected context",
      mime_type: "application/json",
      data: {
        selected_context_items: 1
      },
      source_ids: [],
      metadata: {},
    },
  },
});

test("parseAnalysisSseFrames parses atomic attributed answers and preserves completed output", () => {
  const chunks = [
    'event: run_started\ndata: {"event":"run_started","run_id":"run_123","sequence":0,"node":"session","input":"How is my runway?","thread_id":"session-1","assistant_id":null,"metadata":{"surface":"cli"}}\n\n',
    'event: work_activity\ndata: {"event":"work_activity","run_id":"run_123","sequence":1,"node":"retrieval","item_id":"run_123:reviewing_context","activity_key":"reviewing_context","status":"completed","duration_ms":12,"metadata":{"selected_item_count":1},"source":"orchestrator"}\n\n',
    `event: answer_document\ndata: ${JSON.stringify(buildAnswerDocumentEvent().data)}\n\n`,
    `event: run_completed\ndata: ${JSON.stringify(buildRunCompletedEvent().data)}\n\n`,
  ];

  let remaining = "";
  const events = [];

  for (const chunk of chunks) {
    const parsed = parseAnalysisSseFrames(remaining + chunk);
    remaining = parsed.remaining;
    events.push(...parsed.events);
  }

  assert.equal(remaining, "");
  assert.deepEqual(
    events.map((event) => event.event),
    ["run_started", "work_activity", "answer_document", "run_completed"]
  );

  const activity = events[1];
  assert.equal(activity?.event, "work_activity");
  if (activity?.event === "work_activity") {
    assert.equal(activity.data.activity_key, "reviewing_context");
  }

  const published = events[2];
  assert.equal(published?.event, "answer_document");
  if (published?.event === "answer_document") {
    assert.equal(published.data.document.plain_text, "Final\n\nStable runway");
    assert.equal(published.data.attribution.graph_hash, "b".repeat(64));
  }

  const commit = events.at(-1);
  assert.ok(commit);
  assert.equal(commit.event, "run_completed");
  assert.equal(renderAnswerDocument(commit.data.output.document), "Final\n\nStable runway");
  assert.equal(commit.data.output.document.document_id, commit.data.output.attribution.document_id);
});

test("parseAnalysisSseFrames rejects unsupported and mismatched frames", () => {
  const parsed = parseAnalysisSseFrames(
    [
      'event: partial_answer\ndata: {"event":"partial_answer","run_id":"run_123","sequence":1,"node":"synthesis","delta":"unterminated"}\n\n',
      `event: run_completed\ndata: ${JSON.stringify(buildRunFailedEvent("mismatch").data)}\n\n`,
      'event: run_started\ndata: {"event":"run_started","run_id":"run_legacy","sequence":0,"node":"session","graph":"removed-runtime-identity","input":"legacy"}\n\n',
      `event: artifact\ndata: ${JSON.stringify(buildArtifactEvent().data)}\n\n`,
    ].join("")
  );

  assert.equal(parsed.remaining, "");
  assert.deepEqual(parsed.events.map((event) => event.event), ["artifact"]);
  const artifactEvent = parsed.events[0];
  assert.equal(artifactEvent?.event, "artifact");
  if (artifactEvent?.event === "artifact") {
    assert.equal(artifactEvent.data.artifact.artifact_id, "artifact_1");
  }
});

test("parseAnalysisSseFrames rejects terminal output without attributed document", () => {
  const incomplete = {
    event: "run_completed",
    run_id: "run_123",
    sequence: 2,
    node: null,
    output: {
      artifacts: [],
      usage: null,
      duration_ms: null,
      provider_model: null,
    },
  };
  const parsed = parseAnalysisSseFrames(
    `event: run_completed\ndata: ${JSON.stringify(incomplete)}\n\n`
  );

  assert.equal(parsed.remaining, "");
  assert.deepEqual(parsed.events, []);
});

test("parseAnalysisSseFrames accepts the complete current lifecycle event surface", () => {
  const base = { run_id: "run_123", node: "runtime" };
  const payloads = [
    {
      ...base,
      event: "work_update",
      sequence: 1,
      item_id: "work_1",
      provider_turn: 0,
      state: "working",
      label_key: "working",
      related_call_ids: [],
      source: "runtime_policy",
    },
    {
      ...base,
      event: "tool_permission_request",
      sequence: 2,
      call_id: "call_1",
      tool_name: "ledger_query",
      item_id: "item_1",
      output_index: 0,
      provider_turn: 0,
      arguments: {},
      reason: "Requires ledger access",
      matched_rule: null,
      display: null,
    },
    {
      ...base,
      event: "tool_permission_resolved",
      sequence: 3,
      call_id: "call_1",
      tool_name: "ledger_query",
      item_id: "item_1",
      output_index: 0,
      provider_turn: 0,
      decision: "allow",
      reason: null,
      matched_rule: null,
      display: null,
    },
    {
      ...base,
      event: "tool_result",
      sequence: 4,
      call_id: "call_1",
      tool_name: "ledger_query",
      item_id: "item_1",
      output_index: 0,
      provider_turn: 0,
      status: "success",
      summary: "Loaded",
      output: {},
      artifacts: [],
      duration_ms: 5,
      display: null,
      execution_group: null,
    },
    {
      ...base,
      event: "verification",
      sequence: 5,
      verifier: "guardian",
      status: "passed",
      summary: "Attribution graph is closed",
      graph_hash: "b".repeat(64),
      issues: [],
      checked_claim_count: 0,
      checked_mention_count: 0,
      checked_formula_count: 0,
    },
    {
      ...base,
      event: "reasoning_delta",
      sequence: 6,
      delta: "Checking sources",
      elapsed_ms: 15,
    },
    {
      ...base,
      event: "reasoning",
      sequence: 7,
      reasoning_tokens: 12,
    },
    {
      ...base,
      event: "assistant_message_started",
      sequence: 8,
      item_id: "commentary_1",
      phase: "commentary",
      output_index: 0,
    },
    {
      ...base,
      event: "assistant_message_delta",
      sequence: 9,
      item_id: "commentary_1",
      phase: "commentary",
      output_index: 0,
      delta: "Finishing",
    },
    {
      ...base,
      event: "assistant_message",
      sequence: 10,
      item_id: "commentary_1",
      phase: "commentary",
      output_index: 0,
      text: "Finishing",
    },
  ];
  const stream = payloads
    .map((payload) => `event: ${payload.event}\ndata: ${JSON.stringify(payload)}\n\n`)
    .join("");

  const parsed = parseAnalysisSseFrames(stream);

  assert.equal(parsed.remaining, "");
  assert.deepEqual(
    parsed.events.map((event) => event.event),
    payloads.map((payload) => payload.event)
  );
});

test("ApiClient sends admin CSRF header for JSON admin mutations", async (t) => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ input: RequestInfo | URL; init?: RequestInit }> = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ input, init });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "content-type": "application/json" }
    });
  };
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const api = new ApiClient(config);
  await api.post("/admin/accounts/reconcile-opening");

  assert.equal(calls.length, 1);
  const headers = fetchHeadersFromCall(calls[0]!.input, calls[0]!.init);
  assert.equal(getHeader(headers, "Authorization"), "Bearer cli-token");
  assert.equal(getHeader(headers, "X-Vestry-Admin"), "1");
});

test("ApiClient sends admin CSRF header for multipart admin mutations", async (t) => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ input: RequestInfo | URL; init?: RequestInit }> = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ input, init });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "content-type": "application/json" }
    });
  };
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "vestry-cli-"));
  t.after(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });
  const csvPath = path.join(tmpDir, "cookie.csv");
  fs.writeFileSync(csvPath, "date,amount\n2026-01-01,1\n", "utf-8");

  const api = new ApiClient(config);
  await api.postMultipart(
    "/admin/reset/run",
    "file",
    csvPath,
    { apply: "true" },
    { "X-Vestry-Admin-Confirm": "RESET" }
  );

  assert.equal(calls.length, 1);
  const headers = fetchHeadersFromCall(calls[0]!.input, calls[0]!.init);
  assert.equal(getHeader(headers, "Authorization"), "Bearer cli-token");
  assert.equal(getHeader(headers, "X-Vestry-Admin"), "1");
  assert.equal(getHeader(headers, "X-Vestry-Admin-Confirm"), "RESET");
});
