import assert from "node:assert/strict";
import test from "node:test";

import { runHeadless } from "../headless";
import type { AnalysisSseEvent, ApiClient } from "./client";
import { parseAnalysisSseFrames } from "./client";

const runwayFact = {
  id: "fact_0001",
  source: "quant",
  kind: "metric",
  label: "Runway",
  numeric_value: 7.5,
  display_value: "7.5 months",
  unit: "months",
  currency: null,
  query_timestamp: "2026-03-23T00:00:00Z",
  tool_name: "quant_runway",
  api_endpoint: null,
  field_path: null,
  raw_fields: null,
  url: null,
  calculation_method: "cash / burn",
  confidence: 1,
  fact_scope: "user_financial",
  group: "runway",
  display_order: 0
} as const;

test("parseAnalysisSseFrames parses chunked SSE frames and preserves document_commit payload", () => {
  const chunks = [
    'event: log\ndata: {"type":"log","agent":"strategist","action":"Synth',
    'esizing response","timestamp":1,"metadata":null,"elapsed_ms":12,"phase":"synthesis"}\n\n',
    `event: fact_upsert\ndata: ${JSON.stringify({ fact: runwayFact })}\n\n`,
    `event: document_commit\ndata: ${JSON.stringify({
      document: {
        blocks: [
          {
            id: "block_0001",
            type: "paragraph",
            parts: [{ kind: "text", text: "Runway is stable." }]
          }
        ]
      },
      facts: [runwayFact],
      formulas: {
        runway_months: "\\\\frac{cash}{burn}"
      },
      formula_fact_ids: {
        runway_months: ["fact_0001"]
      },
      stream_version: "sse_v1",
      markdown_compat: "# Runway\n\n7.5 months"
    })}\n\n`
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
    ["log", "fact_upsert", "document_commit"]
  );

  const commit = events.at(-1);
  assert.ok(commit);
  assert.equal(commit.event, "document_commit");
  assert.equal(commit.data.stream_version, "sse_v1");
  assert.equal(commit.data.markdown_compat, "# Runway\n\n7.5 months");
  assert.deepEqual(commit.data.formulas, {
    runway_months: "\\\\frac{cash}{burn}"
  });
  assert.equal(commit.data.facts[0]?.id, "fact_0001");
});

test("runHeadless uses analyze SSE and prints markdown_compat in text mode", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;
  let seenPath = "";
  let seenBody: unknown;

  const events: AnalysisSseEvent[] = [
    {
      event: "log",
      data: {
        type: "log",
        agent: "strategist",
        action: "Synthesizing response",
        timestamp: 1,
        metadata: null,
        elapsed_ms: 12,
        phase: "synthesis"
      }
    },
    {
      event: "document_commit",
      data: {
        document: { blocks: [] },
        facts: [],
        formulas: {},
        formula_fact_ids: {},
        stream_version: "sse_v1",
        markdown_compat: "# Final\n\nStable runway"
      }
    }
  ];

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(path: string, body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      seenPath = path;
      seenBody = body;
      for (const event of events) {
        onEvent(event);
      }
    }
  } as unknown as ApiClient;

  try {
    await runHeadless(api, {
      query: "How is my runway?",
      provider: "xai",
      sessionId: "session-1",
      outputFormat: "text"
    });
  } finally {
    process.stdout.write = originalWrite;
  }

  assert.equal(seenPath, "/agents/analyze/sse");
  assert.deepEqual(seenBody, {
    query: "How is my runway?",
    provider: "xai",
    session_id: "session-1"
  });
  assert.equal(writes.join(""), "# Final\n\nStable runway\n");
});

test("runHeadless derives text fallback from structured document when markdown_compat is missing", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent({
        event: "document_commit",
        data: {
          document: {
            blocks: [
              {
                id: "block_0001",
                type: "heading",
                parts: [{ kind: "text", text: "Runway" }]
              },
              {
                id: "block_0002",
                type: "paragraph",
                parts: [
                  { kind: "text", text: "Your runway is " },
                  { kind: "fact", fact_id: "fact_0001" },
                  { kind: "text", text: " remaining." }
                ]
              }
            ]
          },
          facts: [runwayFact],
          formulas: {},
          formula_fact_ids: {},
          stream_version: "sse_v1"
        }
      });
    }
  } as unknown as ApiClient;

  try {
    await runHeadless(api, {
      query: "How is my runway?",
      outputFormat: "text"
    });
  } finally {
    process.stdout.write = originalWrite;
  }

  assert.equal(writes.join(""), "Runway\n\nYour runway is 7.5 months remaining.\n");
});

test("runHeadless ignores whitespace-only markdown_compat and falls back to structured document", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent({
        event: "document_commit",
        data: {
          document: {
            blocks: [
              {
                id: "block_0001",
                type: "heading",
                parts: [{ kind: "text", text: "Runway" }]
              },
              {
                id: "block_0002",
                type: "paragraph",
                parts: [
                  { kind: "text", text: "Your runway is " },
                  { kind: "fact", fact_id: "fact_0001" },
                  { kind: "text", text: " remaining." }
                ]
              }
            ]
          },
          facts: [runwayFact],
          formulas: {},
          formula_fact_ids: {},
          stream_version: "sse_v1",
          markdown_compat: "   \n\t"
        }
      });
    }
  } as unknown as ApiClient;

  try {
    await runHeadless(api, {
      query: "How is my runway?",
      outputFormat: "text"
    });
  } finally {
    process.stdout.write = originalWrite;
  }

  assert.equal(writes.join(""), "Runway\n\nYour runway is 7.5 months remaining.\n");
});

test("runHeadless prefers terminal document_commit after recoverable error", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent({
        event: "error",
        data: {
          type: "error",
          detail: "Temporary narrative opcode mismatch",
          code: "ROLLOUT_RECOVERABLE",
          recoverable: true
        }
      });
      onEvent({
        event: "document_commit",
        data: {
          document: {
            blocks: [
              {
                id: "block_0001",
                type: "paragraph",
                parts: [{ kind: "text", text: "Recovered final output." }]
              }
            ]
          },
          facts: [],
          formulas: {},
          formula_fact_ids: {},
          stream_version: "sse_v1"
        }
      });
    }
  } as unknown as ApiClient;

  try {
    await runHeadless(api, {
      query: "How is my runway?",
      outputFormat: "text"
    });
  } finally {
    process.stdout.write = originalWrite;
  }

  assert.equal(writes.join(""), "Recovered final output.\n");
});

test("runHeadless does not throw in json mode when recoverable error is followed by document_commit", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent({
        event: "error",
        data: {
          type: "error",
          detail: "Temporary narrative opcode mismatch",
          code: "ROLLOUT_RECOVERABLE",
          recoverable: true
        }
      });
      onEvent({
        event: "document_commit",
        data: {
          document: {
            blocks: [
              {
                id: "block_0001",
                type: "paragraph",
                parts: [{ kind: "text", text: "Recovered final output." }]
              }
            ]
          },
          facts: [],
          formulas: {},
          formula_fact_ids: {},
          stream_version: "sse_v1"
        }
      });
    }
  } as unknown as ApiClient;

  try {
    await runHeadless(api, {
      query: "How is my runway?",
      outputFormat: "json"
    });
  } finally {
    process.stdout.write = originalWrite;
  }

  const output = writes.join("");
  assert.match(output, /"event": "error"/);
  assert.match(output, /"event": "document_commit"/);
});
