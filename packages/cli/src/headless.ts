import { randomUUID } from "node:crypto";

import type {
  AnalysisSseEvent,
  ApiClient,
  RunCompletedPayload,
  RunFailedPayload,
} from "./api/client";
import { printJson, printText } from "./output";

export interface HeadlessOptions {
  query: string;
  provider?: "xai" | "gemini";
  providerModel?: string;
  sessionId?: string;
  outputFormat: "json" | "text";
}

export async function runHeadless(api: ApiClient, opts: HeadlessOptions): Promise<void> {
  const sessionId = opts.sessionId || randomUUID();
  let committedResult: RunCompletedPayload | null = null;
  let failedResult: RunFailedPayload | null = null;
  let streamedAnswer = "";
  const allEvents: AnalysisSseEvent[] = [];

  await api.streamSse(
    "/agents/analyze/sse",
    {
      query: opts.query,
      provider: opts.provider,
      provider_model: opts.providerModel,
      session_id: sessionId
    },
    (event) => {
      allEvents.push(event);
      if (opts.outputFormat === "json") {
        printJson(event);
      }

      if (event.event === "answer_delta") {
        streamedAnswer += event.data.delta;
      }

      if (event.event === "run_completed") {
        committedResult = event.data;
      }

      if (event.event === "run_failed") {
        failedResult = event.data;
      }
    }
  );

  const terminalFailure = failedResult as RunFailedPayload | null;
  if (terminalFailure !== null) {
    throw new Error(terminalFailure.error.message);
  }

  const terminalResult = committedResult as RunCompletedPayload | null;
  if (terminalResult === null) {
    throw new Error("LangGraph stream ended without a terminal event.");
  }

  if (opts.outputFormat === "text") {
    const terminalAnswer = terminalResult.output.answer.text;
    const fallbackAnswer =
      terminalAnswer.trim().length > 0 ? terminalAnswer : streamedAnswer;

    if (fallbackAnswer.length > 0) {
      printText(fallbackAnswer);
      return;
    }

    const tail = terminalResult ?? allEvents.at(-1);
    printText(JSON.stringify(tail ?? {}, null, 2));
    return;
  }
}
