type ParsedDecimal = {
  coefficient: bigint
  scale: number
}

const DECIMAL_PATTERN = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))$/

const powerOfTen = (exponent: number) => 10n ** BigInt(exponent)

function parseDecimal(value: string): ParsedDecimal | null {
  const match = value.trim().match(DECIMAL_PATTERN)
  if (!match) return null
  const [, sign, whole = '0', fractionFromWhole = '', fractionOnly = ''] = match
  const fraction = fractionOnly || fractionFromWhole
  const digits = `${whole}${fraction}`.replace(/^0+(?=\d)/, '')
  const unsigned = BigInt(digits || '0')
  return {
    coefficient: sign === '-' && unsigned !== 0n ? -unsigned : unsigned,
    scale: fraction.length,
  }
}

function formatDecimal({ coefficient, scale }: ParsedDecimal): string {
  if (coefficient === 0n) return '0'
  const negative = coefficient < 0n
  const absolute = (negative ? -coefficient : coefficient).toString().padStart(scale + 1, '0')
  const whole = scale === 0 ? absolute : absolute.slice(0, -scale)
  const fraction = scale === 0 ? '' : absolute.slice(-scale).replace(/0+$/, '')
  return `${negative ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`
}

function formatDecimalAtSourceScale({ coefficient, scale }: ParsedDecimal): string {
  const negative = coefficient < 0n
  const absolute = (negative ? -coefficient : coefficient).toString().padStart(scale + 1, '0')
  const whole = scale === 0 ? absolute : absolute.slice(0, -scale)
  const fraction = scale === 0 ? '' : absolute.slice(-scale)
  const groupedWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${negative ? '-' : ''}${groupedWhole}${fraction ? `.${fraction}` : ''}`
}

function alignScale(value: ParsedDecimal, scale: number): bigint {
  return value.coefficient * powerOfTen(scale - value.scale)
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
  const quotient = absolute / divisor
  const remainder = absolute % divisor
  const rounded = remainder * 2n >= divisor ? quotient + 1n : quotient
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
  if (unit && /^[A-Z]{3}$/.test(unit)) {
    const symbol = new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: unit,
      currencyDisplay: 'symbol',
    })
      .formatToParts(0)
      .find((part) => part.type === 'currency')?.value
    const negative = formatted.startsWith('-')
    const unsigned = negative ? formatted.slice(1) : formatted
    return `${negative ? '-' : ''}${symbol ?? `${unit} `}${unsigned}`
  }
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

export function compareGoalDecimals(left: string, right: string): number | null {
  const leftValue = parseDecimal(left)
  const rightValue = parseDecimal(right)
  if (!leftValue || !rightValue) return null
  const scale = Math.max(leftValue.scale, rightValue.scale)
  const leftCoefficient = alignScale(leftValue, scale)
  const rightCoefficient = alignScale(rightValue, scale)
  return leftCoefficient === rightCoefficient ? 0 : leftCoefficient > rightCoefficient ? 1 : -1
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

export function divideGoalDecimals(
  numerator: string,
  denominator: string,
  fractionDigits: number
): string | null {
  const top = parseDecimal(numerator)
  const bottom = parseDecimal(denominator)
  if (!top || !bottom || bottom.coefficient === 0n) return null
  const negative = top.coefficient < 0n !== bottom.coefficient < 0n
  const topAbsolute = top.coefficient < 0n ? -top.coefficient : top.coefficient
  const bottomAbsolute = bottom.coefficient < 0n ? -bottom.coefficient : bottom.coefficient
  const scaledTop = topAbsolute * powerOfTen(bottom.scale + fractionDigits)
  const scaledBottom = bottomAbsolute * powerOfTen(top.scale)
  const quotient = scaledTop / scaledBottom
  const remainder = scaledTop % scaledBottom
  const rounded = remainder * 2n >= scaledBottom ? quotient + 1n : quotient
  return formatDecimal({ coefficient: negative ? -rounded : rounded, scale: fractionDigits })
}

export function goalDecimalToNumber(value: string | null | undefined): number | null {
  if (value == null) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}
