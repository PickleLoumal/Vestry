/** UTC midnight for YYYY-MM or YYYY-MM-DD (day ignored if present). */
export function ledgerPeriodToUtcMs(periodOrDay: string): number {
  const ymd = periodOrDay.slice(0, 10)
  const [y, m, d] = ymd.split('-').map(Number)
  if (!Number.isFinite(y) || !Number.isFinite(m)) return 0
  const day = Number.isFinite(d) ? d : 1
  return Date.UTC(y, m - 1, day)
}

export function yearStartUtcMs(year: number): number {
  return Date.UTC(year, 0, 1)
}
