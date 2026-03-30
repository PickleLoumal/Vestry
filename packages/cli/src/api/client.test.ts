import assert from "node:assert/strict";
import test from "node:test";

import { runHeadless } from "../headless";
import type { AnalysisSseEvent, ApiClient } from "./client";
import { parseAnalysisSseFrames } from "./client";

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

test("runHeadless prints the terminal answer text in text mode", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;
  let seenPath = "";
  let seenBody: unknown;

  const events: AnalysisSseEvent[] = [
    buildRunCompletedEvent("# Final\n\nStable runway")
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
      providerModel: "grok-4.20-reasoning",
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
    provider_model: "grok-4.20-reasoning",
    session_id: "session-1"
  });
  assert.equal(writes.join(""), "# Final\n\nStable runway\n");
});

test("runHeadless falls back to streamed answer deltas when the terminal answer is blank", async () => {
  const writes: string[] = [];
  const originalWrite = process.stdout.write;

  process.stdout.write = ((chunk: string | Uint8Array) => {
    writes.push(typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8"));
    return true;
  }) as typeof process.stdout.write;

  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent(buildAnswerDeltaEvent("Runway\n\nYour runway is "));
      onEvent(buildAnswerDeltaEvent("7.5 months remaining."));
      onEvent(buildRunCompletedEvent(""));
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

test("runHeadless throws the run_failed message when the runtime ends in failure", async () => {
  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent(buildRunFailedEvent("Synthesis returned no answer text."));
    }
  } as unknown as ApiClient;

  await assert.rejects(
    () =>
      runHeadless(api, {
      query: "How is my runway?",
      outputFormat: "text"
      }),
    /Synthesis returned no answer text\./
  );
});

test("runHeadless throws when the stream ends without a terminal event", async () => {
  const api = {
    async streamSse(_path: string, _body: unknown, onEvent: (event: AnalysisSseEvent) => void) {
      onEvent(buildAnswerDeltaEvent("Partial answer"));
    }
  } as unknown as ApiClient;

  await assert.rejects(
    () =>
      runHeadless(api, {
        query: "How is my runway?",
        outputFormat: "text"
      }),
    /LangGraph stream ended without a terminal event\./
  );
});
