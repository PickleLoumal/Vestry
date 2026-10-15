import { test } from 'node:test'
import assert from 'node:assert/strict'
import { orderZodConstants } from './order-zod-constants.mjs'

test('moves scalar constraints before their first schema and remains idempotent', () => {
  const source = 'import { z } from "zod";\nexport const Schema = z.number().gt(limit);\nexport const limit = 0;\n'
  const result = orderZodConstants(source)
  assert.ok(result.indexOf('const limit') < result.indexOf('const Schema'))
  assert.ok(result.indexOf('import') < result.indexOf('const limit'))
  assert.equal(orderZodConstants(result), result)
})

test('leaves expressions with runtime dependencies in place', () => {
  const source = 'export const Schema = build(limit);\nexport const limit = getLimit();\n'
  assert.equal(orderZodConstants(source), source)
})
