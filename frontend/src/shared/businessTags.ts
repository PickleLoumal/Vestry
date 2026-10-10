/**
 * Business-tag strings used for dual-layer budgeting / transaction tagging.
 * Keep in sync with `vestry.ledger.tag_query`.
 */

export type BusinessTagCount = {
  tag: string
  count: number
}

export type BusinessTagsPayload = {
  tags: BusinessTagCount[]
  total_transactions_with_business_tag: number
}

/** Default option order when the API has no rows yet. */
export const BUSINESS_TAG_FALLBACK = [
  'Fixed Expenses',
  'Daily Expenses',
  'Unexpected Expenses',
] as const

/** Legacy / seed aliases → user-facing labels. */
const SHORT_TO_LONG: Record<string, string> = {
  fixed: 'Fixed Expenses',
  Fixed: 'Fixed Expenses',
  'fixed expenses': 'Fixed Expenses',
  固定: 'Fixed Expenses',
  固定支出: 'Fixed Expenses',
  daily: 'Daily Expenses',
  Daily: 'Daily Expenses',
  'daily expenses': 'Daily Expenses',
  日常: 'Daily Expenses',
  日常开支: 'Daily Expenses',
  exceptional: 'Unexpected Expenses',
  Exceptional: 'Unexpected Expenses',
  unexpected: 'Unexpected Expenses',
  Unexpected: 'Unexpected Expenses',
  'unexpected expenses': 'Unexpected Expenses',
  意外: 'Unexpected Expenses',
  意外支出: 'Unexpected Expenses',
}

export function longBusinessTagLabel(tag: string): string {
  return SHORT_TO_LONG[tag] ?? tag
}

/** Compact UI label — strip the trailing "Expenses" for the three system tags. */
export function shortBusinessTagLabel(tag: string): string {
  const long = longBusinessTagLabel(tag)
  switch (long) {
    case 'Fixed Expenses':
      return 'Fixed'
    case 'Daily Expenses':
      return 'Daily'
    case 'Unexpected Expenses':
      return 'Unexpected'
    default:
      return tag
  }
}

/** 与某业务标签等价的所有可能写入值（短/长），用于预算 scope 与 map 查找. */
export function businessTagKeysForLookup(label: string): string[] {
  const long = longBusinessTagLabel(label)
  const keys = new Set<string>([label, long])
  for (const [s, l] of Object.entries(SHORT_TO_LONG)) {
    if (l === long || s === label) {
      keys.add(s)
      keys.add(l)
    }
  }
  return Array.from(keys)
}

export function transactionRequiresBudgetTag(type: string): boolean {
  return type === 'expense'
}

export function ledgerBusinessTagCoveredByOptions(tag: string, tagOptions: string[]): boolean {
  const want = longBusinessTagLabel(tag)
  return tagOptions.some((opt) => longBusinessTagLabel(opt) === want)
}

/**
 * Select 的取值：选项为长标签；库里可能仍为短标签.
 */
export function resolveFormTagFromTags(tags: string[] | undefined, tagOptions: string[]): string {
  const fallback = tagOptions[0] ?? BUSINESS_TAG_FALLBACK[0]
  for (const t of tags ?? []) {
    if (tagOptions.includes(t)) return t
    const long = longBusinessTagLabel(t)
    if (tagOptions.includes(long)) return long
  }
  return fallback
}

export function mergeFormTagsForUpdate(
  existingTags: string[] | undefined,
  formTag: string,
  tagOptions: string[]
): string[] {
  const preservedTags = (existingTags ?? []).filter((tag) => !ledgerBusinessTagCoveredByOptions(tag, tagOptions))
  return formTag ? [...preservedTags, formTag] : preservedTags
}

/**
 * 默认长标签在前，再合并 API 返回（已为长标签）及任意额外标签.
 */
export function resolveBusinessTagOptions(payload: BusinessTagsPayload | undefined): string[] {
  const apiTags = payload?.tags?.map((t) => t.tag).filter(Boolean) ?? []
  const merged = new Set<string>([...BUSINESS_TAG_FALLBACK, ...apiTags.map(longBusinessTagLabel)])
  return Array.from(merged)
}
