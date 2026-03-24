import { randomUUID } from "node:crypto";

import type { AnalysisSseEvent, ApiClient, SseDonePayload } from "./api/client";
import { printJson, printText } from "./output";

export interface HeadlessOptions {
  query: string;
  provider?: "xai" | "gemini";
  sessionId?: string;
  outputFormat: "json" | "text";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function renderPartsFallback(commit: SseDonePayload | null): string {
  if (!commit?.parts?.length) {
    return "";
  }

  const factsById = new Map(
    (commit.facts ?? []).map((fact) => [fact.id, fact.display_value])
  );

  return commit.parts
    .map((part) => {
      if (!isRecord(part)) {
        return "";
      }

      if (typeof part.text === "string") {
        return part.text;
      }

      const factId =
        typeof part.fact_id === "string"
          ? part.fact_id
          : typeof part.factId === "string"
            ? part.factId
            : null;
      return factId ? (factsById.get(factId) ?? `[${factId}]`) : "";
    })
    .join("")
    .trim();
}

export async function runHeadless(api: ApiClient, opts: HeadlessOptions): Promise<void> {
  const sessionId = opts.sessionId || randomUUID();
  let committedResult: SseDonePayload | null = null;
  const allEvents: AnalysisSseEvent[] = [];
  let streamError: { detail: string; recoverable: boolean } | null = null;

  await api.streamSse(
    "/agents/analyze/sse",
    {
      query: opts.query,
      provider: opts.provider,
      session_id: sessionId
    },
    (event) => {
      allEvents.push(event);
      if (opts.outputFormat === "json") {
        printJson(event);
      }

      if (event.event === "done") {
        committedResult = event.data;
      }

      if (event.event === "error") {
        streamError = {
          detail: event.data.detail,
          recoverable: event.data.recoverable
        };
      }
    }
  );

  if (opts.outputFormat === "text") {
    const markdownCompat = committedResult?.markdown_compat;
    const markdownFallback =
      markdownCompat && markdownCompat.trim().length > 0
        ? markdownCompat
        : renderPartsFallback(committedResult);
    if (markdownFallback) {
      if (!streamError || streamError.recoverable) {
        printText(markdownFallback);
        return;
      }
    }

    if (streamError) {
      throw new Error(streamError.detail);
    }

    if (markdownFallback) {
      printText(markdownFallback);
      return;
    }

    const tail = committedResult ?? allEvents.at(-1);
    printText(JSON.stringify(tail ?? {}, null, 2));
    return;
  }

  if (streamError) {
    if (streamError.recoverable && committedResult) {
      return;
    }
    throw new Error(streamError.detail);
  }
}
