import { ToolExecutionGroupSchema } from '@/shared/api'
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
})
