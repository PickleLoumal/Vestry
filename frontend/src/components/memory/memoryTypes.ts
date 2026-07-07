/**
 * Memory taxonomy mirror (PR D)
 *
 * Source of truth for the canonical memory types lives in
 * `vestry/orchestrator/prompts/memory_taxonomy.py::MEMORY_TYPES`.
 * The frontend cannot import that file, so we mirror the tuple here
 * with descriptions tuned for the operator surface.
 *
 * If MEMORY_TYPES ever changes, update this file too — backend tests
 * (`tests/test_admin_curated_create.py`) hit every type and would fail
 * if drift creeps in, and the OpenAPI codegen does NOT enumerate the
 * type because the route signature uses a free-form `str`.
 */

export interface MemoryTypeMeta {
  /** Slug; matches MEMORY_TYPES on the backend. */
  value: string
  /** Human-friendly filter label. */
  label: string
  /** Two-line description for the create dialog. */
  description: string
  /** True if creating this type from the UI requires `force=true`. */
  requiresForce: boolean
}

export const MEMORY_TYPES: readonly MemoryTypeMeta[] = [
  {
    value: 'user_profile',
    label: 'User profile',
    description:
      'Stable facts about the user (goals, constraints, preferences). Long-lived, low-volume.',
    requiresForce: false,
  },
  {
    value: 'feedback',
    label: 'Feedback',
    description: 'How the user wants to be communicated with — tone, format, what to avoid.',
    requiresForce: false,
  },
  {
    value: 'financial_state',
    label: 'Financial state',
    description:
      'Point-in-time financial situations summarized in narrative form. Numbers should normally come from tools — only override if you know what you are doing.',
    requiresForce: true,
  },
  {
    value: 'playbook',
    label: 'Playbook',
    description:
      'Reusable reasoning recipes (e.g. "for vacation budgets, always check passive income first").',
    requiresForce: false,
  },
] as const

export const DEFAULT_MEMORY_TYPE = MEMORY_TYPES[0].value

export function getMemoryTypeMeta(value: string): MemoryTypeMeta | undefined {
  return MEMORY_TYPES.find((meta) => meta.value === value)
}
