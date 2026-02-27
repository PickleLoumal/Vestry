import { randomUUID } from "node:crypto";

import type { ApiClient } from "./api/client";
import { printJson, printText } from "./output";

export interface HeadlessOptions {
  query: string;
  provider?: "xai" | "gemini";
  sessionId?: string;
  outputFormat: "json" | "text";
}

export async function runHeadless(api: ApiClient, opts: HeadlessOptions): Promise<void> {
  const sessionId = opts.sessionId || randomUUID();
  let finalMarkdown = "";
  const allChunks: unknown[] = [];
  let errorMessage: string | null = null;

  await api.streamNdjson(
    "/agents/analyze/stream",
    {
      query: opts.query,
      provider: opts.provider,
      session_id: sessionId
    },
    (chunk) => {
      allChunks.push(chunk);
      if (opts.outputFormat === "json") {
        printJson(chunk);
      }
      if (
        typeof chunk === "object" &&
        chunk !== null &&
        "type" in chunk
      ) {
        const typed = chunk as { type?: string; markdown?: unknown; message?: unknown; error?: unknown };
        if (typed.type === "result") {
          finalMarkdown = String(typed.markdown ?? "");
        }
        if (typed.type === "error") {
          errorMessage = String(typed.message ?? typed.error ?? "Headless stream returned error chunk");
        }
      }
    }
  );

  if (errorMessage) {
    throw new Error(errorMessage);
  }

  if (opts.outputFormat === "text") {
    if (finalMarkdown) {
      printText(finalMarkdown);
      return;
    }
    const tail = allChunks.at(-1);
    printText(typeof tail === "string" ? tail : JSON.stringify(tail ?? {}, null, 2));
  }
}
