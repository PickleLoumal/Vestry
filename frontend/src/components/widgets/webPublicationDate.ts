import { isWebPageBody } from './webCitationExcerpt'
import type { EvidenceItem } from '@vestry/runtime-contracts'

const months = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

function calendarDate(year: string, month: number, day: string): string | null {
  const y = Number(year), d = Number(day)
  const date = new Date(Date.UTC(y, month - 1, d))
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== d) return null
  return `${year}-${String(month).padStart(2, '0')}-${day.padStart(2, '0')}`
}

/** Read a date, never derive publication from capture time or a relative age. */
function dateLine(line: string): string | null {
  const iso = line.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$/)
  if (iso) return calendarDate(iso[1], Number(iso[2]), iso[3])
  const named = line.match(/^(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+)?(\d{1,2})\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{4})(?:,?\s+\d{1,2}:\d{2}(?:\s*[AP]M)?(?:\s+[A-Z]{2,5})?)?(?:\s*\([^)]*ago\))?$/i)
  return named ? calendarDate(named[3], months.indexOf(named[2].slice(0, 3).toLowerCase()) + 1, named[1]) : null
}

export function webPublicationDate(item: EvidenceItem): string | null {
  const detail = item.metadata.detail
  const metadata = detail && typeof detail === 'object' && !Array.isArray(detail)
    ? { ...detail, ...item.metadata } : item.metadata
  for (const key of ['published_at', 'page_age']) {
    const value = metadata[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  if (!isWebPageBody(item)) return null
  // Legacy captures retain text only. Restrict recovery to the article header,
  // with an explicit publication label or a date immediately before reading time.
  const lines = item.display_value.slice(0, 12000).split('\n').map(line => line.trim()).filter(Boolean)
  const found = new Set<string>()
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index]
    const labeled = line.match(/^(?:Published(?:\s+(?:on|at))?|发布日期|发布时间)\s*[:：]?\s+(.+)$/i)
    const readingTime = /^[·∙•]?\s*\d+\s+min(?:ute)?s?\s+read\b/i.test(lines[index + 1] ?? '')
    const date = labeled ? dateLine(labeled[1]) : readingTime ? dateLine(line) : null
    if (date) found.add(date)
    if (readingTime) break
  }
  return found.size === 1 ? [...found][0] : null
}
