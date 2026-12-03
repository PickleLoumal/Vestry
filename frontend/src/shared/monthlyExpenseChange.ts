import {
  alignScale,
  fixedDecimalText,
  formatDecimal,
  parseDecimal,
  powerOfTen,
  roundedQuotient,
} from '@/lib/decimal'
import { moneyDisplayString } from '@/lib/utils'
import type { CashFlowItem } from '@/shared/api/generated/model/cashFlowItem'

type Amount = CashFlowItem['expense']

export function monthlyExpenseChange(
  current: Amount | null | undefined,
  previous: Amount | null | undefined,
  fractionDigits: number
) {
  const cur = current == null ? null : parseDecimal(fixedDecimalText(current))
  const prev = previous == null ? null : parseDecimal(fixedDecimalText(previous))
  if (!cur || !prev || prev.coefficient === 0n) return null
  const scale = Math.max(cur.scale, prev.scale)
  const baseline = alignScale(prev, scale)
  const delta = alignScale(cur, scale) - baseline
  const magnitude = delta < 0n ? -delta : delta
  const denominator = baseline < 0n ? -baseline : baseline
  // Apply the 0.05% display threshold before rounding the percentage.
  const flat = magnitude * 2000n < denominator
  const percent = formatDecimal({
    coefficient: roundedQuotient(magnitude * powerOfTen(fractionDigits + 2), denominator),
    scale: fractionDigits,
  })
  return {
    flat,
    direction: delta < 0n ? ('down' as const) : ('up' as const),
    pct: moneyDisplayString(percent, '', { minimumFractionDigits: fractionDigits }),
  }
}
