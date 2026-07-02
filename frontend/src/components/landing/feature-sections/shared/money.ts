export const hkdMAmount = (value: number) => `${(value / 1_000_000).toFixed(2)}M`

export const hkdKAmount = (value: number) => `${Math.round(value / 1_000)}k`

export const formatTableMillions = (value: number, sign = '') => `${sign}${hkdMAmount(value)}`

export const formatTablePct = (value: number) => `${(value * 100).toFixed(1)}%`
