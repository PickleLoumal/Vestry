const ALLOWED_INSTALLMENT_FREQUENCIES = new Set(['weekly', 'monthly', 'yearly'])

function normalizeInstallmentFrequency(frequency: string): 'weekly' | 'monthly' | 'yearly' {
  const n = frequency.trim().toLowerCase()
  if (ALLOWED_INSTALLMENT_FREQUENCIES.has(n)) return n as 'weekly' | 'monthly' | 'yearly'
  return 'monthly'
}

export function parseLocalDateOnly(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso.trim())
  if (!m) return null
  const y = Number(m[1])
  const mo = Number(m[2])
  const d = Number(m[3])
  if (!Number.isFinite(y) || !Number.isFinite(mo) || !Number.isFinite(d)) return null
  const dt = new Date(y, mo - 1, d)
  if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return null
  return dt
}

function addMonthsLocal(d: Date, months: number): Date {
  const year = d.getFullYear()
  const month = d.getMonth()
  const day = d.getDate()
  const totalMonths = month + months
  const newYear = year + Math.floor(totalMonths / 12)
  const newMonth = ((totalMonths % 12) + 12) % 12
  const dim = new Date(newYear, newMonth + 1, 0).getDate()
  return new Date(newYear, newMonth, Math.min(day, dim))
}

export function advanceInstallmentDueDate(current: Date, frequency: string): Date {
  const norm = normalizeInstallmentFrequency(frequency)
  if (norm === 'weekly') {
    const n = new Date(current)
    n.setDate(n.getDate() + 7)
    return n
  }
  if (norm === 'yearly') {
    return addMonthsLocal(current, 12)
  }
  return addMonthsLocal(current, 1)
}

export function finalInstallmentDueDate(
  startDateIso: string | null,
  frequency: string,
  installmentsTotal: number | null
): Date | null {
  if (!startDateIso || !installmentsTotal || installmentsTotal < 1) return null
  const first = parseLocalDateOnly(startDateIso)
  if (!first) return null
  let due = first
  for (let i = 1; i < installmentsTotal; i++) {
    due = advanceInstallmentDueDate(due, frequency)
  }
  return due
}
