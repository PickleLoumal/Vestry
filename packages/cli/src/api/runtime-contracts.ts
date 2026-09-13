export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export type TextMark = "strong" | "emphasis" | "code" | "strikethrough";

export type InlineNode =
  | { type: "text"; node_id: string; text: string; marks: TextMark[] }
  | {
      type: "link";
      node_id: string;
      href: string;
      text: string;
      title: string | null;
      marks: TextMark[];
    }
  | { type: "inline_math"; node_id: string; value: string }
  | { type: "soft_break"; node_id: string }
  | { type: "hard_break"; node_id: string }
  | {
      type: "evidence_value";
      node_id: string;
      mention_id: string;
      evidence_id: string;
      claim_id: string;
      edge_id: string;
      marks: TextMark[];
    }
  | {
      type: "citation";
      node_id: string;
      mention_id: string;
      evidence_ids: string[];
      claim_id: string;
      edge_id: string;
    };

export interface TableCell {
  cell_id: string;
  inlines: InlineNode[];
}

export type AnswerBlock =
  | { type: "paragraph"; block_id: string; inlines: InlineNode[] }
  | { type: "heading"; block_id: string; level: number; inlines: InlineNode[] }
  | { type: "code_block"; block_id: string; value: string; language: string | null }
  | { type: "math_block"; block_id: string; value: string }
  | { type: "thematic_break"; block_id: string }
  | {
      type: "notice";
      block_id: string;
      tone: "info" | "warning" | "error";
      inlines: InlineNode[];
    }
  | { type: "artifact_ref"; block_id: string; artifact_id: string }
  | { type: "proposal_ref"; block_id: string; group_id: string }
  | { type: "table"; block_id: string; header: TableCell[]; rows: TableCell[][] }
  | {
      type: "list";
      block_id: string;
      ordered: boolean;
      start: number | null;
      items: Array<{ item_id: string; blocks: AnswerBlock[] }>;
    }
  | { type: "blockquote"; block_id: string; blocks: AnswerBlock[] };

export interface AnswerDocument {
  schema_version: 1;
  document_id: string;
  revision: number;
  visibility: "user" | "transient";
  blocks: AnswerBlock[];
  plain_text: string;
  digest: string;
}

export interface CanonicalQuantity {
  decimal_value: string;
  dimension:
    | "currency"
    | "duration"
    | "percentage"
    | "ratio"
    | "rate"
    | "count"
    | "scalar"
    | "shares";
  canonical_unit: string;
  currency: string | null;
  per_unit: string | null;
  measure: string | null;
  entity_scope: string | null;
  temporal_scope: string | null;
  aggregation: string | null;
  scenario_id: string | null;
}

export interface SourceRecord {
  source_id: string;
  source_kind: "quant" | "calc" | "scout" | "ledger" | "web" | "user";
  title: string;
  source_revision: string;
  captured_at: string | null;
  uri: string | null;
  content_hash: string;
  metadata: Record<string, JsonValue>;
}

export interface EvidenceItem {
  evidence_id: string;
  origin_run_id: string;
  origin_call_id: string;
  tool_name: string;
  source: SourceRecord["source_kind"];
  kind: "fact" | "quote" | "observation" | "calculation";
  label: string;
  display_value: string;
  quantity: CanonicalQuantity | null;
  source_revision: string;
  locator: string;
  captured_at: string | null;
  confidence: number | null;
  fingerprint: string;
  source_span_ids: string[];
  metadata: Record<string, JsonValue>;
}

export type EvidenceSpan =
  | {
      kind: "text";
      span_id: string;
      source_id: string;
      source_revision: string;
      start_byte: number;
      end_byte: number;
      quote: string;
      quote_hash: string;
    }
  | {
      kind: "structured";
      span_id: string;
      source_id: string;
      source_revision: string;
      locator: string;
      record_key: string | null;
      value_hash: string;
    };

export interface DocPoint {
  block_id: string;
  leaf_id: string;
  utf8_offset: number;
  affinity: "before" | "after";
}

export interface AnswerSpan {
  span_id: string;
  claim_id: string;
  start: DocPoint;
  end: DocPoint;
  quote: string;
  quote_hash: string;
}

export interface AtomicClaim {
  claim_id: string;
  ordinal: number;
  claim_text: string;
  answer_span_id: string;
  claim_type: "numeric" | "qualitative" | "comparative" | "derived" | "recommendation";
  verifiability: "verifiable" | "interpretive" | "normative";
  entity_scope: string | null;
  temporal_scope: string | null;
  polarity: "positive" | "negative";
}

export interface EvidenceBinding {
  evidence_id: string;
  mention_ids: string[];
  evidence_span_ids: string[];
  role: "premise" | "context" | "counterevidence";
  necessity: "necessary" | "redundant" | "unknown";
}

export interface ClaimEvidenceEdge {
  edge_id: string;
  claim_id: string;
  relation: "supports" | "contradicts" | "insufficient";
  support_mode: "direct" | "derived" | "joint";
  bindings: EvidenceBinding[];
  formula_id: string | null;
  confidence: number;
  evaluator: string;
  explanation: string | null;
}

export interface ClaimAssessment {
  assessment_id: string;
  claim_id: string;
  status:
    | "verified_direct"
    | "verified_derived"
    | "supported_external"
    | "unsupported"
    | "contradicted"
    | "unverifiable"
    | "interpretive";
  edge_ids: string[];
  confidence: number;
  reason_codes: string[];
  authoritative: boolean;
}

export interface FormulaRecord {
  formula_id: string;
  output_evidence_id: string;
  input_evidence_ids: string[];
  expression: string;
  evaluator_version: string;
  precision: number;
  rounding_mode: string;
}

export interface AttributionIssue {
  code: string;
  severity: "info" | "warning" | "error";
  message: string;
  claim_id: string | null;
  evidence_id: string | null;
  mention_id: string | null;
  span_id: string | null;
}

export interface AttributionMetric {
  name: string;
  numerator: number;
  denominator: number;
  value: string;
}

export interface AttributionGraphSnapshot {
  schema_version: 1;
  graph_id: string;
  run_id: string;
  session_id: string;
  document_id: string;
  revision: number;
  sources: SourceRecord[];
  evidence: EvidenceItem[];
  evidence_spans: EvidenceSpan[];
  claims: AtomicClaim[];
  answer_spans: AnswerSpan[];
  edges: ClaimEvidenceEdge[];
  assessments: ClaimAssessment[];
  formulas: FormulaRecord[];
  issues: AttributionIssue[];
  metrics: AttributionMetric[];
  graph_hash: string;
}

export interface ArtifactPayload {
  artifact_id: string;
  kind: "table" | "chart" | "json" | "markdown" | "text" | "formula" | "timeseries" | "other";
  title: string | null;
  mime_type: string;
  data: JsonValue;
  source_ids: string[];
  metadata: Record<string, JsonValue>;
}

export interface TokenUsage {
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
}

export interface RunOutput {
  document: AnswerDocument;
  attribution: AttributionGraphSnapshot;
  artifacts: ArtifactPayload[];
  usage: TokenUsage | null;
  duration_ms: number | null;
  provider_model: string | null;
}

export interface RuntimeEventBase {
  event: string;
  run_id: string;
  sequence: number;
  node: string | null;
}

export interface ProvenanceRecord {
  provenance_id: string;
  source_kind: "ledger" | "tool" | "memory" | "document" | "web" | "market" | "user" | "system" | "derived";
  title: string;
  snippet: string | null;
  locator: {
    uri: string | null;
    path: string | null;
    record_key: string | null;
    start_char: number | null;
    end_char: number | null;
  } | null;
  metadata: Record<string, JsonValue>;
}

export interface ToolDisplayPayload {
  schema_version: 2;
  user_facing_name: string;
  group: string;
  capability_kind: "skill" | "read" | "search" | "command" | "analysis" | "action";
  interaction_kind: "none" | "question" | "permission" | "proposal";
  activity_surface: "work" | "interaction" | "answer_body";
  result_surface: "work" | "interaction" | "answer_body";
  collapse_kind: "default" | "search" | "read" | "list" | "skill";
  result_kind: "text" | "metric" | "table" | "document" | "artifact_ref" | "approval";
  transparent_wrapper: boolean;
  render_grouped: boolean;
  hidden: boolean;
  state: "running" | "success" | "error" | "pending" | "ask" | "allow" | "deny" | "passthrough";
  label: string | null;
  tag: string | null;
  artifact_ref: {
    reference_id: string;
    summary: string | null;
    reference_kind: "json_ref" | "text_ref" | null;
    fetch_tool_name: string | null;
  } | null;
}

export interface ToolExecutionGroup {
  id: string;
  mode: "parallel" | "sequential";
  index: number;
  size: number;
}

export type RuntimeStreamEvent =
  | (RuntimeEventBase & {
      event: "run_started";
      input: string;
      thread_id: string | null;
      assistant_id: string | null;
      metadata: Record<string, JsonValue>;
    })
  | (RuntimeEventBase & {
      event: "work_update";
      item_id: string;
      provider_turn: number;
      state: "working";
      label_key: "working";
      related_call_ids: string[];
      source: "runtime_policy";
    })
  | (RuntimeEventBase & {
      event: "work_activity";
      item_id: string;
      activity_key:
        | "preparing"
        | "reviewing_context"
        | "matching_capabilities"
        | "assembling_context"
        | "preparing_verification"
        | "starting_analysis";
      status: "started" | "completed";
      duration_ms: number | null;
      metadata: Record<string, JsonValue>;
      source: "orchestrator";
    })
  | (RuntimeEventBase & {
      event: "retrieval";
      source: "memory" | "knowledge" | "success_cases" | "domain_knowledge" | "web" | "market" | "ledger" | "skill" | "other";
      query: string;
      items: Array<{ provenance: ProvenanceRecord; score: number | null }>;
      duration_ms: number | null;
    })
  | (RuntimeEventBase & {
      event: "tool_call";
      call_id: string;
      tool_name: string;
      item_id: string | null;
      output_index: number | null;
      provider_turn: number | null;
      arguments: Record<string, JsonValue>;
      display: ToolDisplayPayload | null;
      execution_group: ToolExecutionGroup | null;
    })
  | (RuntimeEventBase & {
      event: "tool_permission_request";
      call_id: string;
      tool_name: string;
      item_id: string | null;
      output_index: number | null;
      provider_turn: number | null;
      arguments: Record<string, JsonValue>;
      reason: string | null;
      matched_rule: string | null;
      display: ToolDisplayPayload | null;
    })
  | (RuntimeEventBase & {
      event: "tool_permission_resolved";
      call_id: string;
      tool_name: string;
      item_id: string | null;
      output_index: number | null;
      provider_turn: number | null;
      decision: "allow" | "ask" | "deny" | "passthrough";
      reason: string | null;
      matched_rule: string | null;
      display: ToolDisplayPayload | null;
    })
  | (RuntimeEventBase & {
      event: "tool_result";
      call_id: string;
      tool_name: string;
      item_id: string | null;
      output_index: number | null;
      provider_turn: number | null;
      status: "success" | "error";
      summary: string | null;
      output: JsonValue | null;
      artifacts: ArtifactPayload[];
      duration_ms: number | null;
      display: ToolDisplayPayload | null;
      execution_group: ToolExecutionGroup | null;
    })
  | (RuntimeEventBase & {
      event: "verification";
      verifier: string;
      status: "passed" | "flagged" | "failed";
      summary: string;
      graph_hash: string;
      issues: AttributionIssue[];
      checked_claim_count: number;
      checked_mention_count: number;
      checked_formula_count: number;
      checked_citation_group_count?: number;
    })
  | (RuntimeEventBase & { event: "reasoning_delta"; delta: string; elapsed_ms?: number })
  | (RuntimeEventBase & { event: "reasoning"; reasoning_tokens: number })
  | (RuntimeEventBase & {
      event: "assistant_message_started";
      item_id: string;
      phase: "commentary";
      output_index: number;
    })
  | (RuntimeEventBase & {
      event: "assistant_message_delta";
      item_id: string;
      phase: "commentary";
      output_index: number;
      delta: string;
    })
  | (RuntimeEventBase & {
      event: "assistant_message";
      item_id: string;
      phase: "commentary";
      text: string;
      output_index: number;
    })
  | (RuntimeEventBase & {
      event: "answer_document";
      document: AnswerDocument;
      attribution: AttributionGraphSnapshot;
    })
  | (RuntimeEventBase & { event: "artifact"; artifact: ArtifactPayload })
  | (RuntimeEventBase & { event: "run_completed"; output: RunOutput })
  | (RuntimeEventBase & {
      event: "run_failed";
      error: {
        code: string | null;
        message: string;
        retryable: boolean;
        details: Record<string, JsonValue>;
      };
    });
