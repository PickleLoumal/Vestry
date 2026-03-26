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

test("parseAnalysisSseFrames parses chunked SSE frames and preserves structured done payload", () => {
  const chunks = [
    'event: thinking\ndata: {"reasoning_tokens":3}\n\n',
    `event: done\ndata: ${JSON.stringify({
      response_id: "resp_123",
      parts: [
        { type: "text", text: "Runway is stable. " },
        { type: "ref", fact_id: "fact_0001" }
      ],
      facts: [runwayFact],
      sources: [],
      approvals: [],
      usage: {
        input_tokens: 10,
        output_tokens: 20,
        reasoning_tokens: 3
      },
      duration_ms: 1200,
      formulas: {
        runway_months: "\\\\frac{cash}{burn}"
      },
      formula_fact_ids: {
        runway_months: ["fact_0001"]
      }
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
    ["thinking", "done"]
  );

  const commit = events.at(-1);
  assert.ok(commit);
  assert.equal(commit.event, "done");
  assert.equal(commit.data.response_id, "resp_123");
  assert.equal("stream_version" in commit.data, false);
  assert.equal("markdown_compat" in commit.data, false);
  assert.deepEqual(commit.data.formulas, {
    runway_months: "\\\\frac{cash}{burn}"
  });
  assert.equal(commit.data.facts[0]?.id, "fact_0001");
});

test("runHeadless uses analyze SSE and prints structured done output in text mode", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;
  let seenPath = "";
  let seenBody: unknown;

  const events: AnalysisSseEvent[] = [
    {
      event: "done",
      data: {
        response_id: "resp_123",
        parts: [{ type: "text", text: "# Final\n\nStable runway" }],
        facts: [],
        sources: [],
        approvals: [],
        usage: {
          input_tokens: 10,
          output_tokens: 20,
          reasoning_tokens: 3
        },
        duration_ms: 1200,
        formulas: {},
        formula_fact_ids: {}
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

test("runHeadless derives text from structured refs in done payload", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent({
        event: "done",
        data: {
          response_id: "resp_123",
          parts: [
            { type: "text", text: "Runway\n\nYour runway is " },
            { type: "ref", fact_id: "fact_0001" },
            { type: "text", text: " remaining." }
          ],
          facts: [runwayFact],
          sources: [],
          approvals: [],
          usage: {
            input_tokens: 10,
            output_tokens: 20,
            reasoning_tokens: 3
          },
          duration_ms: 1200,
          formulas: {},
          formula_fact_ids: {}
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

test("runHeadless prefers terminal done after recoverable error", async () => {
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
          detail: "Temporary structured stream mismatch",
          code: "ROLLOUT_RECOVERABLE",
          recoverable: true
        }
      });
      onEvent({
        event: "done",
        data: {
          response_id: "resp_123",
          parts: [{ type: "text", text: "Recovered final output." }],
          facts: [],
          sources: [],
          approvals: [],
          usage: {
            input_tokens: 10,
            output_tokens: 20,
            reasoning_tokens: 3
          },
          duration_ms: 1200,
          formulas: {},
          formula_fact_ids: {}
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

test("runHeadless does not throw in json mode when recoverable error is followed by done", async () => {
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
          detail: "Temporary structured stream mismatch",
          code: "ROLLOUT_RECOVERABLE",
          recoverable: true
        }
      });
      onEvent({
        event: "done",
        data: {
          response_id: "resp_123",
          parts: [{ type: "text", text: "Recovered final output." }],
          facts: [],
          sources: [],
          approvals: [],
          usage: {
            input_tokens: 10,
            output_tokens: 20,
            reasoning_tokens: 3
          },
          duration_ms: 1200,
          formulas: {},
          formula_fact_ids: {}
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
  assert.match(output, /"event": "done"/);
});
