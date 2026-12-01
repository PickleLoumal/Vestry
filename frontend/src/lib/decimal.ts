export type ParsedDecimal = {
  coefficient: bigint
  scale: number
}

const DECIMAL_PATTERN = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))$/

export const powerOfTen = (exponent: number) => 10n ** BigInt(exponent)

/** JSON decimals may carry an exponent even when the stored amount is exact. */
export function fixedDecimalText(amount: number | string): string {
  const source = String(amount).trim()
  if (!/[eE]/.test(source)) return source
  const match = /^(-?)(\d+)(?:\.(\d+))?[eE]([+-]?\d+)$/.exec(source)
  if (!match) return source
  const [, sign, whole, fraction = '', exponent] = match
  const digits = whole + fraction
  const split = whole.length + Number(exponent)
  // PostgreSQL numeric supports up to 131072 integral and 16383 fractional digits.
  if (split > 131072 || digits.length - split > 16383) return source
  const integer = split <= 0 ? '0' : digits.slice(0, split).padEnd(split, '0')
  const decimal = split <= 0 ? '0'.repeat(-split) + digits : digits.slice(split)
  return sign + integer.replace(/^0+(?=\d)/, '') + (decimal ? `.${decimal}` : '')
}

export function parseDecimal(value: string): ParsedDecimal | null {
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

export function formatDecimal({ coefficient, scale }: ParsedDecimal): string {
  if (coefficient === 0n) return '0'
  const negative = coefficient < 0n
  const absolute = (negative ? -coefficient : coefficient).toString().padStart(scale + 1, '0')
  const whole = scale === 0 ? absolute : absolute.slice(0, -scale)
  const fraction = scale === 0 ? '' : absolute.slice(-scale).replace(/0+$/, '')
  return `${negative ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`
}

export function alignScale(value: ParsedDecimal, scale: number): bigint {
  return value.coefficient * powerOfTen(scale - value.scale)
}

export function compareDecimals(left: string | number, right: string | number): number | null {
  const leftValue = parseDecimal(fixedDecimalText(left))
  const rightValue = parseDecimal(fixedDecimalText(right))
  if (!leftValue || !rightValue) return null
  const scale = Math.max(leftValue.scale, rightValue.scale)
  const leftCoefficient = alignScale(leftValue, scale)
  const rightCoefficient = alignScale(rightValue, scale)
  return leftCoefficient === rightCoefficient ? 0 : leftCoefficient > rightCoefficient ? 1 : -1
}

export function divideDecimals(
  numerator: string | number,
  denominator: string | number,
  fractionDigits: number
): string | null {
  const top = parseDecimal(fixedDecimalText(numerator))
  const bottom = parseDecimal(fixedDecimalText(denominator))
  if (!top || !bottom || bottom.coefficient === 0n) return null
  const negative = top.coefficient < 0n !== bottom.coefficient < 0n
  const topAbsolute = top.coefficient < 0n ? -top.coefficient : top.coefficient
  const bottomAbsolute = bottom.coefficient < 0n ? -bottom.coefficient : bottom.coefficient
  const scaledTop = topAbsolute * powerOfTen(bottom.scale + fractionDigits)
  const scaledBottom = bottomAbsolute * powerOfTen(top.scale)
  const rounded = roundedQuotient(scaledTop, scaledBottom)
  return formatDecimal({ coefficient: negative ? -rounded : rounded, scale: fractionDigits })
}

/** Nonnegative integer ratio, with halfway cases rounded up. */
export function roundedQuotient(numerator: bigint, denominator: bigint): bigint {
  const quotient = numerator / denominator
  return (numerator % denominator) * 2n >= denominator ? quotient + 1n : quotient
}
