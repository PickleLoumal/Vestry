import fs from "node:fs";
import createClient from "openapi-fetch";

import type { CliConfig } from "../config";
import type { components, paths } from "./schema";

export interface RequestOptions {
  query?: Record<string, unknown>;
  path?: Record<string, string | number>;
  body?: unknown;
}

type LogChunk = components["schemas"]["LogChunk"];
type ErrorChunk = components["schemas"]["ErrorChunk"];
type ResultChunk = components["schemas"]["ResultChunk"];
type FactRow = NonNullable<ResultChunk["facts"]>[number];
type NarrativeDocument = NonNullable<ResultChunk["document"]>;

export interface SseFactUpsertPayload {
  fact: FactRow;
}

export interface SseNarrativeOpenPayload {
  block_id: string;
  block_type: "paragraph" | "heading" | "bullet_item";
}

export interface SseNarrativeTextPayload {
  block_id: string;
  text: string;
}

export interface SseNarrativeFactPayload {
  block_id: string;
  fact_id: string;
}

export interface SseNarrativeClosePayload {
  block_id: string;
}

export interface SseDocumentCommitPayload {
  document: NarrativeDocument;
  facts: FactRow[];
  formulas: NonNullable<ResultChunk["formulas"]>;
  formula_fact_ids: NonNullable<ResultChunk["formula_fact_ids"]>;
  stream_version: string;
  markdown_compat?: string | null;
}

export type AnalysisSseEvent =
  | { event: "log"; data: LogChunk }
  | { event: "fact_upsert"; data: SseFactUpsertPayload }
  | { event: "narrative_open"; data: SseNarrativeOpenPayload }
  | { event: "narrative_text"; data: SseNarrativeTextPayload }
  | { event: "narrative_fact"; data: SseNarrativeFactPayload }
  | { event: "narrative_close"; data: SseNarrativeClosePayload }
  | { event: "document_commit"; data: SseDocumentCommitPayload }
  | { event: "error"; data: ErrorChunk };

interface ParsedSseFrame {
  event: string;
  data: string;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const requireRecord = (value: unknown, event: string): Record<string, unknown> => {
  if (!isRecord(value)) {
    throw new Error(`SSE ${event} payload must be a JSON object`);
  }
  return value;
};

const requireString = (
  value: unknown,
  field: string,
  event: string,
): string => {
  if (typeof value !== "string" || value.length === 0) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};

const splitSseFrames = (buffer: string): { frames: string[]; remaining: string } => {
  const frames: string[] = [];
  let normalized = buffer.replace(/\r\n/g, "\n");
  let separatorIndex = normalized.indexOf("\n\n");

  while (separatorIndex >= 0) {
    frames.push(normalized.slice(0, separatorIndex));
    normalized = normalized.slice(separatorIndex + 2);
    separatorIndex = normalized.indexOf("\n\n");
  }

  return { frames, remaining: normalized };
};

const parseSseFrame = (rawFrame: string): ParsedSseFrame | null => {
  const lines = rawFrame
    .split("\n")
    .map((line) => line.trimEnd())
    .filter((line) => !line.startsWith(":"));

  if (lines.length === 0) {
    return null;
  }

  let event = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
      continue;
    }

    if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    }
  }

  if (!dataLines.length) {
    return null;
  }

  return { event, data: dataLines.join("\n") };
};

const toSseErrorChunk = (payload: unknown): ErrorChunk => {
  const record = requireRecord(payload, "error");
  return {
    type: "error",
    detail: requireString(record.detail ?? record.error, "detail", "error"),
    code: typeof record.code === "string" ? record.code : null,
    recoverable: typeof record.recoverable === "boolean" ? record.recoverable : true
  };
};

const toAnalysisSseEvent = (event: string, payload: unknown): AnalysisSseEvent | null => {
  switch (event) {
    case "log":
      return {
        event: "log",
        data: requireRecord(payload, event) as LogChunk
      };
    case "fact_upsert": {
      const record = requireRecord(payload, event);
      if (!isRecord(record.fact)) {
        throw new Error("SSE fact_upsert payload missing fact");
      }
      return {
        event: "fact_upsert",
        data: {
          fact: record.fact as FactRow
        }
      };
    }
    case "narrative_open": {
      const record = requireRecord(payload, event);
      return {
        event: "narrative_open",
        data: {
          block_id: requireString(record.block_id, "block_id", event),
          block_type: requireString(record.block_type, "block_type", event) as SseNarrativeOpenPayload["block_type"]
        }
      };
    }
    case "narrative_text": {
      const record = requireRecord(payload, event);
      return {
        event: "narrative_text",
        data: {
          block_id: requireString(record.block_id, "block_id", event),
          text: typeof record.text === "string" ? record.text : ""
        }
      };
    }
    case "narrative_fact": {
      const record = requireRecord(payload, event);
      return {
        event: "narrative_fact",
        data: {
          block_id: requireString(record.block_id, "block_id", event),
          fact_id: requireString(record.fact_id, "fact_id", event)
        }
      };
    }
    case "narrative_close": {
      const record = requireRecord(payload, event);
      return {
        event: "narrative_close",
        data: {
          block_id: requireString(record.block_id, "block_id", event)
        }
      };
    }
    case "document_commit": {
      const record = requireRecord(payload, event);
      return {
        event: "document_commit",
        data: {
          document: (isRecord(record.document)
            ? record.document
            : { blocks: [] }) as NarrativeDocument,
          facts: Array.isArray(record.facts) ? (record.facts as FactRow[]) : [],
          formulas: isRecord(record.formulas)
            ? (record.formulas as NonNullable<ResultChunk["formulas"]>)
            : {},
          formula_fact_ids: isRecord(record.formula_fact_ids)
            ? (record.formula_fact_ids as NonNullable<ResultChunk["formula_fact_ids"]>)
            : {},
          stream_version: requireString(record.stream_version, "stream_version", event),
          markdown_compat:
            typeof record.markdown_compat === "string"
              ? record.markdown_compat
              : null
        }
      };
    }
    case "error":
      return {
        event: "error",
        data: toSseErrorChunk(payload)
      };
    default:
      return null;
  }
};

const parseAnalysisSseFrame = (rawFrame: string): AnalysisSseEvent | null => {
  const parsedFrame = parseSseFrame(rawFrame);

  if (!parsedFrame) {
    return null;
  }

  const payload = JSON.parse(parsedFrame.data) as unknown;
  return toAnalysisSseEvent(parsedFrame.event, payload);
};

export function parseAnalysisSseFrames(
  buffer: string,
): { events: AnalysisSseEvent[]; remaining: string } {
  const { frames, remaining } = splitSseFrames(buffer);
  const events: AnalysisSseEvent[] = [];

  for (const frame of frames) {
    const parsed = parseAnalysisSseFrame(frame);
    if (parsed) {
      events.push(parsed);
    }
  }

  return { events, remaining };
}

export class ApiClientError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.status = status;
    this.payload = payload;
    this.name = "ApiClientError";
  }
}

export class ApiClient {
  private readonly config: CliConfig;
  private readonly client: ReturnType<typeof createClient<paths>>;

  constructor(config: CliConfig) {
    this.config = config;
    this.client = createClient<paths>({
      baseUrl: config.apiUrl,
      headers: this.buildHeaders()
    });
  }

  getConfig(): CliConfig {
    return this.config;
  }

  private buildHeaders(extra?: HeadersInit): HeadersInit {
    const headers: HeadersInit = {
      "Content-Type": "application/json"
    };
    if (this.config.token) {
      headers.Authorization = `Bearer ${this.config.token}`;
    }
    return { ...headers, ...(extra || {}) };
  }

  private toErrorMessage(status: number, payload: unknown): string {
    if (typeof payload === "object" && payload !== null && "detail" in payload) {
      return String((payload as { detail: unknown }).detail);
    }
    return `API Error ${status}`;
  }

  private toNetworkError(error: unknown): ApiClientError {
    const detail = error instanceof Error ? error.message : String(error);
    return new ApiClientError(0, "Network request failed. Verify API URL and server availability.", {
      detail
    });
  }

  private async execute<T>(fn: () => Promise<T>): Promise<T> {
    try {
      return await fn();
    } catch (error) {
      if (error instanceof ApiClientError) {
        throw error;
      }
      throw this.toNetworkError(error);
    }
  }

  private ensureAuth(): void {
    if (!this.config.token) {
      throw new ApiClientError(
        401,
        "Missing API token. Set VESTRY_API_TOKEN or run `vestry auth set --token <token>`.",
      );
    }
  }

  async get(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.GET(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        }
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async post(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.POST(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async put(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PUT(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async patch(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PATCH(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async delete(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.DELETE(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        }
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async postMultipart(
    path: string,
    fileField: string,
    filePath: string,
    fields?: Record<string, string>,
    extraHeaders?: Record<string, string>,
  ): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const form = new FormData();
      const blob = new Blob([fs.readFileSync(filePath)]);
      form.append(fileField, blob, filePath.split("/").pop() ?? "upload.csv");
      for (const [key, value] of Object.entries(fields ?? {})) {
        form.append(key, value);
      }

      const headers: HeadersInit = {};
      if (this.config.token) {
        headers.Authorization = `Bearer ${this.config.token}`;
      }
      if (extraHeaders) {
        for (const [key, value] of Object.entries(extraHeaders)) {
          headers[key] = value;
        }
      }

      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: "POST",
        headers,
        body: form
      });

      const payload = await response.json().catch(async () => ({ detail: await response.text() }));
      if (!response.ok) {
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return payload;
    });
  }

  async streamNdjson(
    path: string,
    body: unknown,
    onChunk: (chunk: unknown) => void,
  ): Promise<void> {
    this.ensureAuth();
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: "POST",
        headers: this.buildHeaders(),
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        const payload = await response.text().catch(() => "");
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`);
      }

      if (!response.body) {
        throw new ApiClientError(500, "Streaming response had no body");
      }

      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          try {
            onChunk(JSON.parse(trimmed));
          } catch {
            onChunk({ type: "raw", data: trimmed });
          }
        }
      }

      const tail = buffer.trim();
      if (tail) {
        try {
          onChunk(JSON.parse(tail));
        } catch {
          onChunk({ type: "raw", data: tail });
        }
      }
    });
  }

  async streamSse(
    path: string,
    body: unknown,
    onEvent: (event: AnalysisSseEvent) => void,
  ): Promise<void> {
    this.ensureAuth();
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: "POST",
        headers: this.buildHeaders({ Accept: "text/event-stream" }),
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        const payload = await response.text().catch(() => "");
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`);
      }

      if (!response.body) {
        throw new ApiClientError(500, "Streaming response had no body");
      }

      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          buffer += decoder.decode();
          const parsed = parseAnalysisSseFrames(buffer);
          buffer = parsed.remaining;
          for (const event of parsed.events) {
            onEvent(event);
          }

          const tail = buffer.trim();
          if (tail) {
            const lastEvent = parseAnalysisSseFrame(tail);
            if (lastEvent) {
              onEvent(lastEvent);
            }
          }
          break;
        }

        buffer += decoder.decode(value, { stream: true });
        const parsed = parseAnalysisSseFrames(buffer);
        buffer = parsed.remaining;

        for (const event of parsed.events) {
          onEvent(event);
        }
      }
    });
  }
}
