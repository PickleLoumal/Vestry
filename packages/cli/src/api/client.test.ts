import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { ApiClient, type AnalysisSseEvent } from "./client";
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

const buildAnswerDeltaEvent = (delta: string): AnalysisSseEvent => ({
  event: "answer_delta",
  data: {
    event: "answer_delta",
    run_id: "run_123",
    sequence: 1,
    node: "synthesis",
    format: "markdown",
    delta
  }
});

const buildRunCompletedEvent = (text: string): AnalysisSseEvent => ({
  event: "run_completed",
  data: {
    event: "run_completed",
    run_id: "run_123",
    sequence: 2,
    node: null,
    output: {
      answer: {
        format: "markdown",
        text
      },
      evidence: {
        records: [],
        provenance: []
      },
      artifacts: [],
      usage: {
        input_tokens: 10,
        output_tokens: 20,
        reasoning_tokens: 3
      },
      duration_ms: 1200
    }
  }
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
    provenance: [],
    artifact: {
      artifact_id: "artifact_1",
      kind: "json",
      title: "Selected context",
      mime_type: "application/json",
      data: {
        selected_context_items: 1
      },
      provenance_ids: [],
      metadata: {}
    }
  }
});

test("parseAnalysisSseFrames parses chunked runtime SSE frames and preserves completed output", () => {
  const chunks = [
    'event: run_started\ndata: {"event":"run_started","run_id":"run_123","sequence":0,"node":"bootstrap","graph":"vestry_langgraph","input":"How is my runway?","thread_id":"session-1","assistant_id":null,"metadata":{"surface":"cli"}}\n\n',
    `event: answer_delta\ndata: ${JSON.stringify(buildAnswerDeltaEvent("# Final\n\n").data)}\n\n`,
    `event: run_completed\ndata: ${JSON.stringify(buildRunCompletedEvent("# Final\n\nStable runway").data)}\n\n`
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
    ["run_started", "answer_delta", "run_completed"]
  );

  const commit = events.at(-1);
  assert.ok(commit);
  assert.equal(commit.event, "run_completed");
  assert.equal(commit.data.output.answer.text, "# Final\n\nStable runway");
  assert.equal("parts" in commit.data, false);
  assert.equal("facts" in commit.data, false);
});

test("parseAnalysisSseFrames ignores malformed and mismatched frames while preserving valid artifacts", () => {
  const parsed = parseAnalysisSseFrames(
    [
      'event: answer_delta\ndata: {"event":"answer_delta","run_id":"run_123","sequence":1,"node":"synthesis","format":"markdown","delta":"unterminated"\n\n',
      `event: run_completed\ndata: ${JSON.stringify(buildRunFailedEvent("mismatch").data)}\n\n`,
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
