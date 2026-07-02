import fs from "node:fs";
import createClient from "openapi-fetch";

import type { CliConfig } from "../config";
import type { paths } from "./schema";

export interface RequestOptions {
  query?: Record<string, unknown>;
  path?: Record<string, string | number>;
  body?: unknown;
}

type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
}

export interface ProvenanceLocator {
  uri?: string | null;
  path?: string | null;
  record_key?: string | null;
  start_char?: number | null;
  end_char?: number | null;
}

export interface ProvenanceRecord {
  provenance_id: string;
  source_kind: string;
  title: string;
  snippet?: string | null;
  locator?: ProvenanceLocator | null;
  metadata?: Record<string, JsonValue>;
}

export interface EvidenceRecord {
  record_id: string;
  kind: string;
  label: string;
  summary: string;
  value?: JsonValue | null;
  confidence?: number | null;
  provenance_ids?: string[];
  metadata?: Record<string, JsonValue>;
}

export interface ArtifactPayload {
  artifact_id: string;
  kind: string;
  title?: string | null;
  mime_type: string;
  data: JsonValue;
  provenance_ids?: string[];
  metadata?: Record<string, JsonValue>;
}

export interface RuntimeEventBase {
  event: string;
  run_id: string;
  sequence: number;
  node: string | null;
}

export interface RunStartedPayload extends RuntimeEventBase {
  event: "run_started";
  graph: string;
  input: string;
  thread_id?: string | null;
  assistant_id?: string | null;
  metadata?: Record<string, JsonValue>;
}

export interface PhasePayload extends RuntimeEventBase {
  event: "phase";
  phase: string;
  status: "started" | "completed" | "failed";
  message?: string | null;
  metadata?: Record<string, JsonValue>;
}

export interface RetrievalPayload extends RuntimeEventBase {
  event: "retrieval";
  source: string;
  query: string;
  items: Array<{
    provenance: ProvenanceRecord;
    score?: number | null;
  }>;
  duration_ms?: number | null;
}

export interface ToolCallPayload extends RuntimeEventBase {
  event: "tool_call";
  call_id: string;
  tool_name: string;
  arguments: Record<string, JsonValue>;
}

export interface ToolResultPayload extends RuntimeEventBase {
  event: "tool_result";
  call_id: string;
  tool_name: string;
  status: "success" | "error";
  summary?: string | null;
  output?: JsonValue | null;
  provenance: ProvenanceRecord[];
  evidence: EvidenceRecord[];
  artifacts: ArtifactPayload[];
  duration_ms?: number | null;
}

export interface VerificationIssue {
  severity: "info" | "warning" | "error";
  message: string;
  evidence_id?: string | null;
}

export interface VerificationPayload extends RuntimeEventBase {
  event: "verification";
  verifier: string;
  status: "passed" | "flagged" | "failed";
  summary: string;
  provenance: ProvenanceRecord[];
  issues: VerificationIssue[];
  evidence: EvidenceRecord[];
}

export interface AnswerDeltaPayload extends RuntimeEventBase {
  event: "answer_delta";
  format: "markdown" | "text";
  delta: string;
}

export interface ArtifactEventPayload extends RuntimeEventBase {
  event: "artifact";
  provenance: ProvenanceRecord[];
  artifact: ArtifactPayload;
}

export interface RunOutput {
  answer: {
    format: "markdown" | "text";
    text: string;
  };
  evidence: {
    records: EvidenceRecord[];
    provenance: ProvenanceRecord[];
  };
  artifacts: ArtifactPayload[];
  usage: TokenUsage | null;
  duration_ms: number | null;
}

export interface RunCompletedPayload extends RuntimeEventBase {
  event: "run_completed";
  output: RunOutput;
}

export interface RunError {
  code?: string | null;
  message: string;
  retryable: boolean;
  details?: Record<string, JsonValue>;
}

export interface RunFailedPayload extends RuntimeEventBase {
  event: "run_failed";
  error: RunError;
}

type AnalysisSseEnvelope<EventName extends string, Payload> = {
  event: EventName;
  data: Payload;
};

export type AnalysisSseEvent =
  | AnalysisSseEnvelope<"run_started", RunStartedPayload>
  | AnalysisSseEnvelope<"phase", PhasePayload>
  | AnalysisSseEnvelope<"retrieval", RetrievalPayload>
  | AnalysisSseEnvelope<"tool_call", ToolCallPayload>
  | AnalysisSseEnvelope<"tool_result", ToolResultPayload>
  | AnalysisSseEnvelope<"verification", VerificationPayload>
  | AnalysisSseEnvelope<"answer_delta", AnswerDeltaPayload>
  | AnalysisSseEnvelope<"artifact", ArtifactEventPayload>
  | AnalysisSseEnvelope<"run_completed", RunCompletedPayload>
  | AnalysisSseEnvelope<"run_failed", RunFailedPayload>;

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
  allowEmpty = false,
): string => {
  if (typeof value !== "string" || (!allowEmpty && value.length === 0)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};

const requireEnum = <T extends string>(
  value: unknown,
  allowed: readonly T[],
  field: string,
  event: string,
): T => {
  if (typeof value !== "string" || !allowed.includes(value as T)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value as T;
};

const optionalString = (value: unknown): string | null =>
  typeof value === "string" ? value : null;

const optionalNumber = (value: unknown): number | null =>
  typeof value === "number" ? value : null;

const toJsonObject = (value: unknown): Record<string, JsonValue> =>
  isRecord(value) ? (value as Record<string, JsonValue>) : {};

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

const toRuntimeBase = <TEvent extends string>(
  record: Record<string, unknown>,
  event: TEvent,
): RuntimeEventBase & { event: TEvent } => ({
  event,
  run_id: requireString(record.run_id, "run_id", event),
  sequence: typeof record.sequence === "number" ? record.sequence : 0,
  node: typeof record.node === "string" ? record.node : null,
});

const toTokenUsage = (value: unknown): TokenUsage | null => {
  if (!isRecord(value)) {
    return null;
  }

  return {
    input_tokens: typeof value.input_tokens === "number" ? value.input_tokens : 0,
    output_tokens: typeof value.output_tokens === "number" ? value.output_tokens : 0,
    reasoning_tokens:
      typeof value.reasoning_tokens === "number" ? value.reasoning_tokens : 0,
  };
};

const toProvenanceLocator = (value: unknown): ProvenanceLocator | null => {
  if (!isRecord(value)) {
    return null;
  }

  return {
    uri: optionalString(value.uri),
    path: optionalString(value.path),
    record_key: optionalString(value.record_key),
    start_char: optionalNumber(value.start_char),
    end_char: optionalNumber(value.end_char),
  };
};

const toProvenanceRecord = (value: unknown): ProvenanceRecord | null => {
  if (!isRecord(value)) {
    return null;
  }

  return {
    provenance_id: requireString(value.provenance_id, "provenance_id", "provenance"),
    source_kind: requireString(value.source_kind, "source_kind", "provenance"),
    title: requireString(value.title, "title", "provenance"),
    snippet: optionalString(value.snippet),
    locator: toProvenanceLocator(value.locator),
    metadata: toJsonObject(value.metadata),
  };
};

const toProvenanceRecords = (value: unknown): ProvenanceRecord[] =>
  Array.isArray(value)
    ? value.flatMap((entry) => {
        try {
          const record = toProvenanceRecord(entry);
          return record ? [record] : [];
        } catch {
          return [];
        }
      })
    : [];

const toEvidenceRecord = (value: unknown): EvidenceRecord | null => {
  if (!isRecord(value)) {
    return null;
  }

  return {
    record_id: requireString(value.record_id, "record_id", "evidence"),
    kind: requireString(value.kind, "kind", "evidence"),
    label: requireString(value.label, "label", "evidence"),
    summary: requireString(value.summary, "summary", "evidence"),
    value: (value.value as JsonValue | undefined) ?? null,
    confidence: optionalNumber(value.confidence),
    provenance_ids: Array.isArray(value.provenance_ids)
      ? value.provenance_ids.filter((entry): entry is string => typeof entry === "string")
      : [],
    metadata: toJsonObject(value.metadata),
  };
};

const toEvidenceRecords = (value: unknown): EvidenceRecord[] =>
  Array.isArray(value)
    ? value.flatMap((entry) => {
        try {
          const record = toEvidenceRecord(entry);
          return record ? [record] : [];
        } catch {
          return [];
        }
      })
    : [];

const toArtifactPayload = (value: unknown): ArtifactPayload | null => {
  if (!isRecord(value)) {
    return null;
  }

  return {
    artifact_id: requireString(value.artifact_id, "artifact_id", "artifact"),
    kind: requireString(value.kind, "kind", "artifact"),
    title: optionalString(value.title),
    mime_type: requireString(value.mime_type, "mime_type", "artifact"),
    data: (value.data as JsonValue | undefined) ?? null,
    provenance_ids: Array.isArray(value.provenance_ids)
      ? value.provenance_ids.filter((entry): entry is string => typeof entry === "string")
      : [],
    metadata: toJsonObject(value.metadata),
  };
};

const toArtifactPayloads = (value: unknown): ArtifactPayload[] =>
  Array.isArray(value)
    ? value.flatMap((entry) => {
        try {
          const payload = toArtifactPayload(entry);
          return payload ? [payload] : [];
        } catch {
          return [];
        }
      })
    : [];

const toVerificationIssues = (value: unknown): VerificationIssue[] =>
  Array.isArray(value)
    ? value.flatMap((entry) => {
        if (!isRecord(entry)) {
          return [];
        }

        try {
          return [
            {
              severity:
                entry.severity === "warning" || entry.severity === "error"
                  ? entry.severity
                  : "info",
              message: requireString(entry.message, "message", "verification"),
              evidence_id: optionalString(entry.evidence_id),
            },
          ];
        } catch {
          return [];
        }
      })
    : [];

const toRunOutput = (value: unknown): RunOutput => {
  const record = requireRecord(value, "run_completed");
  const answer = requireRecord(record.answer, "run_completed");
  const evidence = isRecord(record.evidence) ? record.evidence : {};

  return {
    answer: {
      format: answer.format === "text" ? "text" : "markdown",
      text: requireString(answer.text, "output.answer.text", "run_completed", true),
    },
    evidence: {
      records: toEvidenceRecords(evidence.records),
      provenance: toProvenanceRecords(evidence.provenance),
    },
    artifacts: toArtifactPayloads(record.artifacts),
    usage: toTokenUsage(record.usage),
    duration_ms: optionalNumber(record.duration_ms),
  };
};

const toAnalysisSseEvent = (event: string, payload: unknown): AnalysisSseEvent | null => {
  const record = requireRecord(payload, event);

  switch (event) {
    case "run_started":
      return {
        event: "run_started",
        data: {
          ...toRuntimeBase(record, event),
          graph: requireString(record.graph, "graph", event),
          input: requireString(record.input, "input", event),
          thread_id: optionalString(record.thread_id),
          assistant_id: optionalString(record.assistant_id),
          metadata: toJsonObject(record.metadata),
        },
      };
    case "phase":
      return {
        event: "phase",
        data: {
          ...toRuntimeBase(record, event),
          phase: requireString(record.phase, "phase", event),
          status: requireEnum(record.status, ["started", "completed", "failed"], "status", event),
          message: optionalString(record.message),
          metadata: toJsonObject(record.metadata),
        },
      };
    case "retrieval":
      return {
        event: "retrieval",
        data: {
          ...toRuntimeBase(record, event),
          source: requireString(record.source, "source", event),
          query: requireString(record.query, "query", event),
          items: Array.isArray(record.items)
            ? record.items.flatMap((entry) => {
                if (!isRecord(entry)) {
                  return [];
                }
                try {
                  const provenance = toProvenanceRecord(entry.provenance);
                  return provenance
                    ? [
                        {
                          provenance,
                          score: optionalNumber(entry.score),
                        },
                      ]
                    : [];
                } catch {
                  return [];
                }
              })
            : [],
          duration_ms: optionalNumber(record.duration_ms),
        },
      };
    case "tool_call":
      return {
        event: "tool_call",
        data: {
          ...toRuntimeBase(record, event),
          call_id: requireString(record.call_id, "call_id", event),
          tool_name: requireString(record.tool_name, "tool_name", event),
          arguments: toJsonObject(record.arguments),
        },
      };
    case "tool_result":
      return {
        event: "tool_result",
        data: {
          ...toRuntimeBase(record, event),
          call_id: requireString(record.call_id, "call_id", event),
          tool_name: requireString(record.tool_name, "tool_name", event),
          status: requireEnum(record.status, ["success", "error"], "status", event),
          summary: optionalString(record.summary),
          output: (record.output as JsonValue | undefined) ?? null,
          provenance: toProvenanceRecords(record.provenance),
          evidence: toEvidenceRecords(record.evidence),
          artifacts: toArtifactPayloads(record.artifacts),
          duration_ms: optionalNumber(record.duration_ms),
        },
      };
    case "verification":
      return {
        event: "verification",
        data: {
          ...toRuntimeBase(record, event),
          verifier: requireString(record.verifier, "verifier", event),
          status: requireEnum(record.status, ["passed", "flagged", "failed"], "status", event),
          summary: requireString(record.summary, "summary", event),
          provenance: toProvenanceRecords(record.provenance),
          issues: toVerificationIssues(record.issues),
          evidence: toEvidenceRecords(record.evidence),
        },
      };
    case "answer_delta":
      return {
        event: "answer_delta",
        data: {
          ...toRuntimeBase(record, event),
          format: requireEnum(record.format, ["markdown", "text"], "format", event),
          delta: requireString(record.delta, "delta", event, true),
        },
      };
    case "artifact": {
      const artifact = toArtifactPayload(record.artifact);
      if (!artifact) {
        throw new Error("SSE artifact payload missing artifact");
      }
      return {
        event: "artifact",
        data: {
          ...toRuntimeBase(record, event),
          provenance: toProvenanceRecords(record.provenance),
          artifact,
        },
      };
    }
    case "run_completed":
      return {
        event: "run_completed",
        data: {
          ...toRuntimeBase(record, event),
          output: toRunOutput(record.output),
        },
      };
    case "run_failed":
      return {
        event: "run_failed",
        data: {
          ...toRuntimeBase(record, event),
          error: (() => {
            const errorRecord = requireRecord(record.error, event);
            return {
              code: optionalString(errorRecord.code),
              message: requireString(errorRecord.message, "message", event),
              retryable:
                typeof errorRecord.retryable === "boolean"
                  ? errorRecord.retryable
                  : false,
              details: toJsonObject(errorRecord.details),
            };
          })(),
        },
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

  let payload: unknown;
  try {
    payload = JSON.parse(parsedFrame.data) as unknown;
  } catch {
    return null;
  }

  if (!isRecord(payload)) {
    return null;
  }

  const payloadEvent = optionalString(payload.event);
  if (!payloadEvent) {
    return null;
  }

  if (parsedFrame.event && parsedFrame.event !== payloadEvent) {
    return null;
  }

  try {
    return toAnalysisSseEvent(payloadEvent, payload);
  } catch {
    return null;
  }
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

  private buildHeaders(
    extra?: Record<string, string>,
    options?: { json?: boolean },
  ): Record<string, string> {
    const headers: Record<string, string> = {};
    if (options?.json !== false) {
      headers["Content-Type"] = "application/json";
    }
    if (this.config.token) {
      headers.Authorization = `Bearer ${this.config.token}`;
    }
    return { ...headers, ...(extra || {}) };
  }

  private adminMutationHeaders(path: string): Record<string, string> | undefined {
    return path === "/admin" || path.startsWith("/admin/")
      ? { "X-Vestry-Admin": "1" }
      : undefined;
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
        headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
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
        headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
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
        headers: this.buildHeaders(this.adminMutationHeaders(path)) as never,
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
        },
        headers: this.buildHeaders(this.adminMutationHeaders(path)) as never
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

      const headers = this.buildHeaders(this.adminMutationHeaders(path), { json: false });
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
