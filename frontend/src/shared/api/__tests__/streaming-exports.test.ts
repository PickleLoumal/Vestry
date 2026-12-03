import {
  AttributedAnswerSchema,
  LogChunkSchema,
  ToolDisplayPayloadSchema,
  ToolExecutionGroupSchema,
  normalizeToolDisplay,
} from '@/shared/api'
import { describe, expect, it } from 'vitest'
import { ToolInvocationOutcomeSchema } from '@vestry/runtime-contracts'

describe('shared runtime schema exports', () => {
  it('accepts discovery as the next action for a tool that has not started', () => {
    const outcome = {
      schema_version: 2,
      kind: 'blocked',
      execution_state: 'not_started',
      side_effect_state: 'none',
      response_action: 'discover',
      error_code: 'search_required',
    }
    expect(ToolInvocationOutcomeSchema.parse(outcome)).toEqual(outcome)
  })

  it('accepts permission preparation failure without claiming an attempted write', () => {
    const outcome = {
      schema_version: 2,
      kind: 'preparation_failed',
      execution_state: 'not_started',
      side_effect_state: 'none',
      response_action: 'continue_without_result',
      error_code: 'messages_bridge_failed',
    }
    expect(ToolInvocationOutcomeSchema.parse(outcome)).toEqual(outcome)
  })

  it('keeps the local thinking-timeline log contract available', () => {
    expect(LogChunkSchema.parse({ type: 'log', agent: 'orchestrator', action: 'Computing' })).toEqual({
      type: 'log',
      agent: 'orchestrator',
      action: 'Computing',
    })
  })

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

  it('exports the canonical tool display schema and runtime normalizer as ESM values', () => {
    const display = normalizeToolDisplay({
      schema_version: 2,
      user_facing_name: 'Search',
      group: 'market',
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

  it('exports the canonical attributed-answer schema as an ESM value', () => {
    expect(AttributedAnswerSchema).toBeDefined()
  })
})
