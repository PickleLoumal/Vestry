import { z } from 'zod'

export type JsonPrimitive = string | number | boolean | null
export type JsonObject = { [key: string]: JsonValue }
export type JsonValue = JsonPrimitive | JsonValue[] | JsonObject

const Sha256Schema = z.string().regex(/^sha256:[0-9a-f]{64}$/)

const JsonValueSchema: z.ZodType<JsonValue> = z.lazy(() =>
  z.union([
    z.string(),
    z.number().finite(),
    z.boolean(),
    z.null(),
    z.array(JsonValueSchema),
    z.record(JsonValueSchema),
  ])
)

const RequiredScenarioClauseSchema = z.object({
  clause_id: z.string().min(1),
  type: z.literal('required_scenario'),
  scenario_id: z.string().min(1),
  required_metrics: z.array(z.string().min(1)),
})

const RequiredMetricClauseSchema = z.object({
  clause_id: z.string().min(1),
  type: z.literal('required_metric'),
  metric_key: z.string().min(1),
  scenario_id: z.string().min(1).nullable(),
})

const RequiredEvidenceClauseSchema = z.object({
  clause_id: z.string().min(1),
  type: z.literal('required_evidence'),
  evidence_key: z.string().min(1),
})

const RequiredDeliverableClauseSchema = z.object({
  clause_id: z.string().min(1),
  type: z.literal('required_deliverable'),
  deliverable_key: z.string().min(1),
})

export const FinancialMissionAcceptanceClauseSchema = z.discriminatedUnion('type', [
  RequiredScenarioClauseSchema,
  RequiredMetricClauseSchema,
  RequiredEvidenceClauseSchema,
  RequiredDeliverableClauseSchema,
])

export const FinancialMissionOutcomeEvaluationPlanSchema = z.object({
  schema_version: z.literal(1),
  method: z.literal('all_clauses'),
  clause_ids: z.array(z.string().min(1)),
})

export const FinancialMissionStatusSchema = z.enum([
  'active',
  'blocked',
  'completed',
  'failed',
  'cancelled',
])

export const FinancialMissionNodeKindSchema = z.enum([
  'research',
  'compute',
  'compare',
  'verify',
  'synthesize',
  'evaluate',
  'publish',
  'monitor',
])

export const FinancialMissionNodeStatusSchema = z.enum([
  'pending',
  'running',
  'succeeded',
  'failed',
  'cancelled',
])

export const FinancialMissionNodeEffectiveStateSchema = z.enum([
  'pending',
  'ready',
  'running',
  'succeeded',
  'failed',
  'cancelled',
  'blocked',
  'stale',
])

export const FinancialMissionNodeSchema = z.object({
  id: z.string().min(1),
  mission_id: z.string().min(1),
  user_id: z.string().min(1),
  node_key: z.string().min(1),
  kind: FinancialMissionNodeKindSchema,
  executor: z.string().min(1),
  title: z.string().min(1),
  instruction: z.string(),
  spec: z.record(JsonValueSchema),
  position: z.number().int().nonnegative(),
  status: FinancialMissionNodeStatusSchema,
  effective_state: FinancialMissionNodeEffectiveStateSchema,
  input_fingerprint: Sha256Schema,
  executed_input_fingerprint: Sha256Schema.nullable(),
  executed_ledger_revision: z.number().int().nonnegative().nullable(),
  output_fingerprint: Sha256Schema.nullable(),
  last_error: z.record(JsonValueSchema).nullable(),
  created_at: z.string().min(1),
  updated_at: z.string().min(1),
})

export const FinancialMissionEdgeSchema = z.object({
  mission_id: z.string().min(1),
  user_id: z.string().min(1),
  prerequisite_node_id: z.string().min(1),
  dependent_node_id: z.string().min(1),
  created_at: z.string().min(1),
})

export const KNOWN_FINANCIAL_MISSION_RESOURCE_KINDS = [
  'decision',
  'finding',
  'evidence_link',
  'artifact',
  'deliverable',
] as const

export type KnownFinancialMissionResourceKind =
  (typeof KNOWN_FINANCIAL_MISSION_RESOURCE_KINDS)[number]

export const FinancialMissionResourceSchema = z.object({
  id: z.string().min(1),
  mission_id: z.string().min(1),
  user_id: z.string().min(1),
  node_id: z.string().nullable(),
  kind: z.string().min(1),
  resource_key: z.string().min(1),
  payload: z.record(JsonValueSchema),
  content_hash: Sha256Schema,
  created_version: z.number().int().nonnegative(),
  updated_version: z.number().int().nonnegative(),
  created_at: z.string().min(1),
  updated_at: z.string().min(1),
})

export const FinancialMissionRecordSchema = z.object({
  id: z.string().min(1),
  user_id: z.string().min(1),
  ledger_id: z.string().min(1),
  origin_session_id: z.string().min(1).nullable(),
  objective: z.string().min(1),
  status: FinancialMissionStatusSchema,
  version: z.number().int().nonnegative(),
  acceptance_clauses: z.array(FinancialMissionAcceptanceClauseSchema),
  outcome_evaluation_plan: FinancialMissionOutcomeEvaluationPlanSchema,
  active_ledger_revision: z.number().int().nonnegative().nullable(),
  token_budget: z.number().int().positive().nullable(),
  tokens_used: z.number().int().nonnegative(),
  deadline_at: z.string().nullable(),
  created_at: z.string().min(1),
  updated_at: z.string().min(1),
  completed_at: z.string().nullable(),
})

export const FinancialMissionSchema = FinancialMissionRecordSchema.extend({
  nodes: z.array(FinancialMissionNodeSchema),
  edges: z.array(FinancialMissionEdgeSchema),
  resources: z.array(FinancialMissionResourceSchema),
})

/** Canonical nested projection emitted by the Mission tools on the Chat stream. */
export const FinancialMissionProjectionSchema = z
  .object({
    mission: FinancialMissionRecordSchema,
    nodes: z.array(FinancialMissionNodeSchema),
    edges: z.array(FinancialMissionEdgeSchema),
    resources: z.array(FinancialMissionResourceSchema),
  })
  .transform(({ mission, nodes, edges, resources }) => ({
    ...mission,
    nodes,
    edges,
    resources,
  }))

export type FinancialMissionAcceptanceClause = z.infer<
  typeof FinancialMissionAcceptanceClauseSchema
>
export type FinancialMissionOutcomeEvaluationPlan = z.infer<
  typeof FinancialMissionOutcomeEvaluationPlanSchema
>
export type FinancialMissionStatus = z.infer<typeof FinancialMissionStatusSchema>
export type FinancialMissionNodeKind = z.infer<typeof FinancialMissionNodeKindSchema>
export type FinancialMissionNodeStatus = z.infer<typeof FinancialMissionNodeStatusSchema>
export type FinancialMissionNodeEffectiveState = z.infer<
  typeof FinancialMissionNodeEffectiveStateSchema
>
export type FinancialMissionNode = z.infer<typeof FinancialMissionNodeSchema>
export type FinancialMissionEdge = z.infer<typeof FinancialMissionEdgeSchema>
export type FinancialMissionResource = z.infer<typeof FinancialMissionResourceSchema>
export type FinancialMission = z.infer<typeof FinancialMissionSchema>
