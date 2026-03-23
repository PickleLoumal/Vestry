import { randomUUID } from "node:crypto";

import type { AnalysisSseEvent, ApiClient, SseDocumentCommitPayload } from "./api/client";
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

function renderDocumentFallback(commit: SseDocumentCommitPayload | null): string {
  if (!commit?.document?.blocks?.length) {
    return "";
  }

  const factsById = new Map(
    (commit.facts ?? []).map((fact) => [fact.id, fact.display_value])
  );

  const blocks = commit.document.blocks
    .map((block) => {
      const parts = Array.isArray(block.parts) ? block.parts : [];
      const text = parts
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
          if (factId) {
            return factsById.get(factId) ?? "";
          }

          if (typeof part.display_value === "string") {
            return part.display_value;
          }
          if (typeof part.displayValue === "string") {
            return part.displayValue;
          }
          if (typeof part.label === "string") {
            return part.label;
          }
          return "";
        })
        .join("")
        .trim();

      if (!text) {
        return "";
      }

      return block.type === "bullet_item" ? `- ${text}` : text;
    })
    .filter((block) => block.length > 0);

  return blocks.join("\n\n");
}

export async function runHeadless(api: ApiClient, opts: HeadlessOptions): Promise<void> {
  const sessionId = opts.sessionId || randomUUID();
  let committedDocument: SseDocumentCommitPayload | null = null;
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

      if (event.event === "document_commit") {
        committedDocument = event.data;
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
    const markdownCompat = committedDocument?.markdown_compat;
    const markdownFallback =
      markdownCompat && markdownCompat.trim().length > 0
        ? markdownCompat
        : renderDocumentFallback(committedDocument);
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

    const tail = committedDocument ?? allEvents.at(-1);
    printText(JSON.stringify(tail ?? {}, null, 2));
    return;
  }

  if (streamError) {
    if (streamError.recoverable && committedDocument) {
      return;
    }
    throw new Error(streamError.detail);
  }
}
