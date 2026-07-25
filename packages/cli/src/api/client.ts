import fs from "node:fs";
import createClient from "openapi-fetch";

import type { CliConfig } from "../config";
import type {
  AnswerDocument,
  ArtifactPayload,
  AttributionGraphSnapshot,
  RunOutput,
  RuntimeStreamEvent,
} from "./runtime-contracts";
import type { paths } from "./schema";

export type {
  AnswerDocument,
  ArtifactPayload,
  AttributionGraphSnapshot,
  JsonValue,
  RunOutput,
  RuntimeStreamEvent,
} from "./runtime-contracts";

export interface RequestOptions {
  query?: Record<string, unknown>;
  path?: Record<string, string | number>;
  body?: unknown;
}

type AnalysisSseEnvelope<Payload extends RuntimeStreamEvent> =
  Payload extends RuntimeStreamEvent
    ? { event: Payload["event"]; data: Payload }
    : never;

export type AnalysisSseEvent = AnalysisSseEnvelope<RuntimeStreamEvent>;

/** Terminal-friendly rendering keeps the server-authored attributed document intact. */
export const renderAnswerDocument = (document: AnswerDocument): string =>
  document.plain_text;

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

const requireNumber = (value: unknown, field: string, event: string): number => {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};

const requireInteger = (value: unknown, field: string, event: string): number => {
  const parsed = requireNumber(value, field, event);
  if (!Number.isInteger(parsed) || parsed < 0) {
    throw new Error(`SSE ${event} payload has invalid ${field}`);
  }
  return parsed;
};

const requireBoolean = (value: unknown, field: string, event: string): boolean => {
  if (typeof value !== "boolean") {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};

const requireArray = (value: unknown, field: string, event: string): unknown[] => {
  if (!Array.isArray(value)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};

const requireHash = (value: unknown, field: string, event: string): string => {
  const hash = requireString(value, field, event);
  if (!/^[a-f0-9]{64}$/.test(hash)) {
    throw new Error(`SSE ${event} payload has invalid ${field}`);
  }
  return hash;
};

const requireStringArray = (
  value: unknown,
  field: string,
  event: string,
): string[] =>
  requireArray(value, field, event).map((entry, index) =>
    requireString(entry, `${field}[${index}]`, event)
  );

const rejectField = (
  record: Record<string, unknown>,
  field: string,
  event: string,
): void => {
  if (field in record) {
    throw new Error(`SSE ${event} payload contains removed field ${field}`);
  }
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

const validateRuntimeBase = (
  record: Record<string, unknown>,
  event: string,
): void => {
  if (record.event !== event) {
    throw new Error(`SSE ${event} payload event mismatch`);
  }
  requireString(record.run_id, "run_id", event);
  requireInteger(record.sequence, "sequence", event);
  if (record.node !== null && typeof record.node !== "string") {
    throw new Error(`SSE ${event} payload has invalid node`);
  }
};

const validateInline = (value: unknown, event: string): void => {
  const inline = requireRecord(value, event);
  requireString(inline.node_id, "document.blocks[].inlines[].node_id", event);
  const type = requireEnum(
    inline.type,
    [
      "text",
      "link",
      "inline_math",
      "soft_break",
      "hard_break",
      "evidence_value",
      "citation",
    ],
    "document.blocks[].inlines[].type",
    event,
  );

  if (type === "text" || type === "link") {
    requireString(inline.text, "document.blocks[].inlines[].text", event, true);
    requireArray(inline.marks, "document.blocks[].inlines[].marks", event);
  }
  if (type === "link") {
    requireString(inline.href, "document.blocks[].inlines[].href", event);
  }
  if (type === "inline_math") {
    requireString(inline.value, "document.blocks[].inlines[].value", event, true);
  }
  if (type === "evidence_value") {
    requireString(inline.mention_id, "document evidence mention_id", event);
    requireString(inline.evidence_id, "document evidence evidence_id", event);
    requireString(inline.claim_id, "document evidence claim_id", event);
    requireString(inline.edge_id, "document evidence edge_id", event);
    requireArray(inline.marks, "document evidence marks", event);
  }
  if (type === "citation") {
    requireString(inline.mention_id, "document citation mention_id", event);
    requireStringArray(inline.evidence_ids, "document citation evidence_ids", event);
    requireString(inline.claim_id, "document citation claim_id", event);
    requireString(inline.edge_id, "document citation edge_id", event);
  }
};

const validateTableCell = (value: unknown, event: string): void => {
  const cell = requireRecord(value, event);
  requireString(cell.cell_id, "document table cell_id", event);
  requireArray(cell.inlines, "document table inlines", event).forEach((inline) =>
    validateInline(inline, event)
  );
};

const validateAnswerBlock = (value: unknown, event: string): void => {
  const block = requireRecord(value, event);
  requireString(block.block_id, "document.blocks[].block_id", event);
  const type = requireEnum(
    block.type,
    [
      "paragraph",
      "heading",
      "code_block",
      "math_block",
      "thematic_break",
      "notice",
      "artifact_ref",
      "proposal_ref",
      "table",
      "list",
      "blockquote",
    ],
    "document.blocks[].type",
    event,
  );

  if (type === "paragraph" || type === "heading" || type === "notice") {
    requireArray(block.inlines, "document.blocks[].inlines", event).forEach((inline) =>
      validateInline(inline, event)
    );
  }
  if (type === "heading") {
    const level = requireInteger(block.level, "document heading level", event);
    if (level < 1 || level > 6) {
      throw new Error(`SSE ${event} payload has invalid document heading level`);
    }
  }
  if (type === "code_block" || type === "math_block") {
    requireString(block.value, "document block value", event, true);
  }
  if (type === "artifact_ref") {
    requireString(block.artifact_id, "document artifact_id", event);
  }
  if (type === "proposal_ref") {
    requireString(block.group_id, "document group_id", event);
  }
  if (type === "table") {
    requireArray(block.header, "document table header", event).forEach((cell) =>
      validateTableCell(cell, event)
    );
    requireArray(block.rows, "document table rows", event).forEach((row) =>
      requireArray(row, "document table row", event).forEach((cell) =>
        validateTableCell(cell, event)
      )
    );
  }
  if (type === "list") {
    requireBoolean(block.ordered, "document list ordered", event);
    requireArray(block.items, "document list items", event).forEach((value) => {
      const item = requireRecord(value, event);
      requireString(item.item_id, "document list item_id", event);
      requireArray(item.blocks, "document list blocks", event).forEach((child) =>
        validateAnswerBlock(child, event)
      );
    });
  }
  if (type === "blockquote") {
    requireArray(block.blocks, "document blockquote blocks", event).forEach((child) =>
      validateAnswerBlock(child, event)
    );
  }
};

const toAnswerDocument = (value: unknown, event: string): AnswerDocument => {
  const document = requireRecord(value, event);
  if (document.schema_version !== 1) {
    throw new Error(`SSE ${event} payload has unsupported document schema_version`);
  }
  requireString(document.document_id, "document.document_id", event);
  const revision = requireInteger(document.revision, "document.revision", event);
  if (revision < 1) {
    throw new Error(`SSE ${event} payload has invalid document.revision`);
  }
  requireEnum(document.visibility, ["user", "transient"], "document.visibility", event);
  requireArray(document.blocks, "document.blocks", event).forEach((block) =>
    validateAnswerBlock(block, event)
  );
  requireString(document.plain_text, "document.plain_text", event, true);
  requireHash(document.digest, "document.digest", event);
  return document as unknown as AnswerDocument;
};

const toAttributionGraph = (
  value: unknown,
  event: string,
): AttributionGraphSnapshot => {
  const graph = requireRecord(value, event);
  if (graph.schema_version !== 1) {
    throw new Error(`SSE ${event} payload has unsupported attribution schema_version`);
  }
  requireString(graph.graph_id, "attribution.graph_id", event);
  requireString(graph.run_id, "attribution.run_id", event);
  requireString(graph.session_id, "attribution.session_id", event);
  requireString(graph.document_id, "attribution.document_id", event);
  const revision = requireInteger(graph.revision, "attribution.revision", event);
  if (revision < 1) {
    throw new Error(`SSE ${event} payload has invalid attribution.revision`);
  }
  for (const field of [
    "sources",
    "evidence",
    "evidence_spans",
    "claims",
    "answer_spans",
    "edges",
    "assessments",
    "formulas",
    "issues",
    "metrics",
  ]) {
    requireArray(graph[field], `attribution.${field}`, event);
  }
  requireHash(graph.graph_hash, "attribution.graph_hash", event);
  return graph as unknown as AttributionGraphSnapshot;
};

const validateAttributedAnswer = (
  document: AnswerDocument,
  attribution: AttributionGraphSnapshot,
  runId: string,
  event: string,
): void => {
  if (document.document_id !== attribution.document_id) {
    throw new Error(`SSE ${event} document and attribution ids differ`);
  }
  if (document.revision !== attribution.revision) {
    throw new Error(`SSE ${event} document and attribution revisions differ`);
  }
  if (runId !== attribution.run_id) {
    throw new Error(`SSE ${event} run_id and attribution.run_id differ`);
  }
};

const toArtifactPayload = (value: unknown, event: string): ArtifactPayload => {
  const artifact = requireRecord(value, event);
  requireString(artifact.artifact_id, "artifact.artifact_id", event);
  requireEnum(
    artifact.kind,
    ["table", "chart", "json", "markdown", "text", "formula", "timeseries", "other"],
    "artifact.kind",
    event,
  );
  requireString(artifact.mime_type, "artifact.mime_type", event);
  if (!("data" in artifact)) {
    throw new Error(`SSE ${event} payload missing artifact.data`);
  }
  requireStringArray(artifact.source_ids, "artifact.source_ids", event);
  requireRecord(artifact.metadata, event);
  return artifact as unknown as ArtifactPayload;
};

const toRunOutput = (value: unknown, runId: string): RunOutput => {
  const event = "run_completed";
  const output = requireRecord(value, event);
  const document = toAnswerDocument(output.document, event);
  const attribution = toAttributionGraph(output.attribution, event);
  validateAttributedAnswer(document, attribution, runId, event);
  requireArray(output.artifacts, "output.artifacts", event).forEach((artifact) =>
    toArtifactPayload(artifact, event)
  );
  if (output.usage !== null) {
    const usage = requireRecord(output.usage, event);
    requireInteger(usage.input_tokens, "output.usage.input_tokens", event);
    requireInteger(usage.cached_input_tokens, "output.usage.cached_input_tokens", event);
    requireInteger(usage.output_tokens, "output.usage.output_tokens", event);
    requireInteger(usage.reasoning_tokens, "output.usage.reasoning_tokens", event);
  }
  if (output.duration_ms !== null) {
    requireInteger(output.duration_ms, "output.duration_ms", event);
  }
  if (output.provider_model !== null) {
    requireString(output.provider_model, "output.provider_model", event);
  }
  return output as unknown as RunOutput;
};

const validateToolDisplay = (value: unknown, event: string): void => {
  if (value === null) return;
  const display = requireRecord(value, event);
  if (display.schema_version !== 2) {
    throw new Error(`SSE ${event} payload has unsupported display schema_version`);
  }
  requireString(display.user_facing_name, "display.user_facing_name", event);
  requireString(display.group, "display.group", event);
  requireEnum(
    display.capability_kind,
    ["skill", "read", "search", "command", "analysis", "action"],
    "display.capability_kind",
    event,
  );
  requireEnum(
    display.interaction_kind,
    ["none", "question", "permission", "proposal"],
    "display.interaction_kind",
    event,
  );
  requireEnum(
    display.activity_surface,
    ["work", "interaction", "answer_body"],
    "display.activity_surface",
    event,
  );
  requireEnum(
    display.result_surface,
    ["work", "interaction", "answer_body"],
    "display.result_surface",
    event,
  );
};

const toAnalysisSseEvent = (event: string, payload: unknown): AnalysisSseEvent | null => {
  const record = requireRecord(payload, event);
  validateRuntimeBase(record, event);

  const envelope = (): AnalysisSseEvent => ({
    event: record.event,
    data: record,
  } as unknown as AnalysisSseEvent);

  switch (event) {
    case "run_started":
      rejectField(record, "graph", event);
      requireString(record.input, "input", event);
      requireRecord(record.metadata, event);
      return envelope();
    case "work_update":
      requireString(record.item_id, "item_id", event);
      requireInteger(record.provider_turn, "provider_turn", event);
      requireEnum(record.state, ["working"], "state", event);
      requireEnum(record.label_key, ["working"], "label_key", event);
      requireStringArray(record.related_call_ids, "related_call_ids", event);
      requireEnum(record.source, ["runtime_policy"], "source", event);
      return envelope();
    case "work_activity":
      requireString(record.item_id, "item_id", event);
      requireEnum(
        record.activity_key,
        [
          "preparing",
          "reviewing_context",
          "matching_capabilities",
          "assembling_context",
          "preparing_verification",
          "starting_analysis",
        ],
        "activity_key",
        event,
      );
      requireEnum(record.status, ["started", "completed"], "status", event);
      if (record.duration_ms !== null) {
        requireInteger(record.duration_ms, "duration_ms", event);
      }
      requireRecord(record.metadata, event);
      requireEnum(record.source, ["orchestrator"], "source", event);
      return envelope();
    case "retrieval":
      requireEnum(
        record.source,
        ["memory", "knowledge", "success_cases", "domain_knowledge", "web", "market", "ledger", "skill", "other"],
        "source",
        event,
      );
      requireString(record.query, "query", event);
      requireArray(record.items, "items", event);
      return envelope();
    case "tool_call":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireRecord(record.arguments, event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_permission_request":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireRecord(record.arguments, event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_permission_resolved":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireEnum(record.decision, ["allow", "ask", "deny", "passthrough"], "decision", event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_result":
      rejectField(record, "provenance", event);
      rejectField(record, "evidence", event);
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireEnum(record.status, ["success", "error"], "status", event);
      requireArray(record.artifacts, "artifacts", event).forEach((artifact) =>
        toArtifactPayload(artifact, event)
      );
      validateToolDisplay(record.display, event);
      return envelope();
    case "verification":
      rejectField(record, "provenance", event);
      rejectField(record, "evidence", event);
      requireString(record.verifier, "verifier", event);
      requireEnum(record.status, ["passed", "flagged", "failed"], "status", event);
      requireString(record.summary, "summary", event);
      requireHash(record.graph_hash, "graph_hash", event);
      requireArray(record.issues, "issues", event);
      requireInteger(record.checked_claim_count, "checked_claim_count", event);
      requireInteger(record.checked_mention_count, "checked_mention_count", event);
      requireInteger(record.checked_formula_count, "checked_formula_count", event);
      return envelope();
    case "reasoning_delta":
      requireString(record.delta, "delta", event, true);
      return envelope();
    case "reasoning":
      requireInteger(record.reasoning_tokens, "reasoning_tokens", event);
      return envelope();
    case "assistant_message_started":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      return envelope();
    case "assistant_message_delta":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      requireString(record.delta, "delta", event, true);
      return envelope();
    case "assistant_message":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      requireString(record.text, "text", event);
      return envelope();
    case "answer_document": {
      const document = toAnswerDocument(record.document, event);
      const attribution = toAttributionGraph(record.attribution, event);
      validateAttributedAnswer(
        document,
        attribution,
        requireString(record.run_id, "run_id", event),
        event,
      );
      return envelope();
    }
    case "artifact":
      rejectField(record, "provenance", event);
      toArtifactPayload(record.artifact, event);
      return envelope();
    case "run_completed":
      toRunOutput(record.output, requireString(record.run_id, "run_id", event));
      return envelope();
    case "run_failed": {
      const errorRecord = requireRecord(record.error, event);
      requireString(errorRecord.message, "error.message", event);
      requireBoolean(errorRecord.retryable, "error.retryable", event);
      requireRecord(errorRecord.details, event);
      return envelope();
    }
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
