import { test } from 'node:test'
import assert from 'node:assert/strict'
import { deepSeekGatewayCost } from '../src/deepseek-cost.js'

test('selects peak boundaries, holidays and weekends from the shared tariff', () => {
  for (const [at, input] of [
    ['2026-10-12T00:59:59Z', 0.15],
    ['2026-10-12T01:00:00Z', 0.30],
    ['2026-10-12T03:59:59Z', 0.30],
    ['2026-10-12T04:00:00Z', 0.15],
    ['2026-10-12T05:59:59Z', 0.15],
    ['2026-10-12T06:00:00Z', 0.30],
    ['2026-10-12T09:59:59Z', 0.30],
    ['2026-10-12T10:00:00Z', 0.15],
    ['2026-10-10T02:00:00Z', 0.15],
    ['2026-10-07T02:00:00Z', 0.15],
    ['2026-10-12T09:00:00+08:00', 0.30],
  ]) {
    const { rates } = deepSeekGatewayCost('deepseek-flash', new Date(at))
    assert.equal(rates.per_token_in, input / 1_000_000, at)
    assert.equal(rates.per_token_out, (input === 0.30 ? 1.20 : 0.60) / 1_000_000, at)
    assert.equal(rates.per_cache_read_token, ((input === 0.30 ? 0.006 : 0.003) - input) / 1_000_000, at)
  }
})

test('respects observed Pro prices without rewriting earlier tariff history', () => {
  assert.equal(deepSeekGatewayCost('deepseek-v4-pro', new Date('2026-10-12T01:00:00Z')).rates.per_token_in, 0.30 / 1_000_000)
  const { rates } = deepSeekGatewayCost('deepseek-v4-pro', new Date('2026-10-31T08:00:00Z'))
  assert.deepEqual(rates, {
    per_token_in: 0.66 / 1_000_000,
    per_cache_read_token: (0.022 - 0.66) / 1_000_000,
    per_token_out: 1.98 / 1_000_000,
  })
  assert.equal(deepSeekGatewayCost('unknown'), null)
  assert.equal(deepSeekGatewayCost('deepseek-flash', new Date('2026-07-01T00:00:00Z')), null)
})

test('custom-provider cache credits reproduce inclusive-input costs without counting reasoning twice', () => {
  const { rates } = deepSeekGatewayCost('deepseek-flash', new Date('2026-10-31T08:00:00Z'))
  for (const cached of [0, 600, 1000]) {
    const cloudflareCost = 1000 * rates.per_token_in + cached * rates.per_cache_read_token + 100 * rates.per_token_out
    const providerCost = ((1000 - cached) * 0.15 + cached * 0.003 + 100 * 0.60) / 1_000_000
    assert.ok(Math.abs(cloudflareCost - providerCost) < 1e-12)
    assert.ok(cloudflareCost > 0)
  }
})
