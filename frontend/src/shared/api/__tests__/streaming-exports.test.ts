import {
  AnalysisPartSchema,
  ToolDisplayPayloadSchema,
  ToolExecutionGroupSchema,
  normalizeToolDisplay,
} from '@/shared/api'
import { describe, expect, it } from 'vitest'

describe('shared runtime schema exports', () => {
  it('exports ToolExecutionGroupSchema as a runtime ESM value', () => {
    expect(
      ToolExecutionGroupSchema.parse({
        id: 'tool-group:call-1',
        mode: 'parallel',
        index: 0,
        size: 2,
      })
    ).toEqual({
      id: 'tool-group:call-1',
      mode: 'parallel',
      index: 0,
      size: 2,
    })
  })

  it('exports versioned tool display schemas and the runtime normalizer as ESM values', () => {
    const display = normalizeToolDisplay({
      schema_version: 2,
      user_facing_name: 'Search',
      group: 'scout',
      capability_kind: 'search',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
      collapse_kind: 'search',
      result_kind: 'text',
      state: 'running',
    })

    expect(display).not.toBeNull()
    expect(ToolDisplayPayloadSchema.parse(display)).toMatchObject({
      schema_version: 2,
      capability_kind: 'search',
    })
  })

  it('accepts canonical proposal references in structured answer parts', () => {
    expect(
      AnalysisPartSchema.parse({
        type: 'proposal_ref',
        group_id: 'proposal-group-1',
      })
    ).toEqual({
      type: 'proposal_ref',
      group_id: 'proposal-group-1',
    })
    expect(AnalysisPartSchema.safeParse({ type: 'proposal_ref', group_id: '' }).success).toBe(false)
  })
})
