import {
  type ParsedDecimal,
  alignScale,
  formatDecimal,
  parseDecimal,
  powerOfTen,
  roundedQuotient,
} from '@/lib/decimal'

function formatDecimalAtSourceScale({ coefficient, scale }: ParsedDecimal): string {
  const negative = coefficient < 0n
  const absolute = (negative ? -coefficient : coefficient).toString().padStart(scale + 1, '0')
  const whole = scale === 0 ? absolute : absolute.slice(0, -scale)
  const fraction = scale === 0 ? '' : absolute.slice(-scale)
  const groupedWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${negative ? '-' : ''}${groupedWhole}${fraction ? `.${fraction}` : ''}`
}

function roundedToScale(value: ParsedDecimal, targetScale: number): ParsedDecimal {
  if (value.scale <= targetScale) {
    return {
      coefficient: value.coefficient * powerOfTen(targetScale - value.scale),
      scale: targetScale,
    }
  }
  const divisor = powerOfTen(value.scale - targetScale)
  const negative = value.coefficient < 0n
  const absolute = negative ? -value.coefficient : value.coefficient
  const rounded = roundedQuotient(absolute, divisor)
  return { coefficient: negative ? -rounded : rounded, scale: targetScale }
}

export function normalizeGoalDecimal(value: string): string | null {
  const parsed = parseDecimal(value)
  return parsed ? formatDecimal(parsed) : null
}

/** Rounds a canonical Decimal without crossing the JavaScript number boundary. */
export function roundGoalDecimal(value: string, fractionDigits: number): string | null {
  if (!Number.isInteger(fractionDigits) || fractionDigits < 0) return null
  const parsed = parseDecimal(value)
  return parsed ? formatDecimal(roundedToScale(parsed, fractionDigits)) : null
}

/** Formats a canonical Decimal without crossing the JavaScript number boundary. */
export function formatGoalDecimalExact(value: string): string | null {
  const parsed = parseDecimal(value)
  return parsed ? formatDecimalAtSourceScale(parsed) : null
}

/** Adds grouping separators while preserving an in-progress decimal edit exactly. */
export function formatGoalDecimalInput(value: string): string {
  const ungrouped = value.replaceAll(',', '')
  const match = /^([+-]?)(\d*)(\.\d*)?$/.exec(ungrouped)
  if (!match) return value
  const [, sign, whole, fraction = ''] = match
  const groupedWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${sign}${groupedWhole}${fraction}`
}

export function formatGoalDecimalValue(
  value: string | null | undefined,
  unit: string | null,
  options: { monthsLabel?: 'mo' | 'months' } = {}
): string | null {
  if (value == null) return null
  const formatted = formatGoalDecimalExact(value)
  if (formatted === null) return null
  if (unit === 'percent') return `${formatted}%`
  if (unit === 'months') return `${formatted} ${options.monthsLabel ?? 'months'}`
  return unit ? `${formatted} ${unit}` : formatted
}

export function normalizeGoalDecimalPrecision(
  value: string,
  maximumFractionDigits: number,
  maximumDigits = Number.POSITIVE_INFINITY
): string | null {
  const normalized = normalizeGoalDecimal(value)
  if (normalized === null) return null
  const parsed = parseDecimal(normalized)
  const significantDigits = normalized.replace('-', '').replace('.', '').replace(/^0+/, '').length
  return parsed !== null &&
    parsed.scale <= maximumFractionDigits &&
    Math.max(1, significantDigits) <= maximumDigits
    ? normalized
    : null
}

export function addGoalDecimals(left: string, right: string): string | null {
  const leftValue = parseDecimal(left)
  const rightValue = parseDecimal(right)
  if (!leftValue || !rightValue) return null
  const scale = Math.max(leftValue.scale, rightValue.scale)
  return formatDecimal({
    coefficient: alignScale(leftValue, scale) + alignScale(rightValue, scale),
    scale,
  })
}

export function multiplyGoalDecimals(
  left: string,
  right: string,
  fractionDigits: number
): string | null {
  const leftValue = parseDecimal(left)
  const rightValue = parseDecimal(right)
  if (!leftValue || !rightValue) return null
  return formatDecimal(
    roundedToScale(
      {
        coefficient: leftValue.coefficient * rightValue.coefficient,
        scale: leftValue.scale + rightValue.scale,
      },
      fractionDigits
    )
  )
}

export function goalDecimalToNumber(value: string | null | undefined): number | null {
  if (value == null) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}
