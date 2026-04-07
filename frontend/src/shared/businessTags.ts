/**
 * Business-tag strings used for dual-layer budgeting / transaction tagging.
 * 与后端一致：对外统一为长标签（日常开支 / 固定支出 / 意外支出）。
 */

export type BusinessTagCount = {
  tag: string
  count: number
}

export type BusinessTagsPayload = {
  tags: BusinessTagCount[]
  total_transactions_with_business_tag: number
}

/** API 无数据时的默认选项顺序（长标签）. */
export const BUSINESS_TAG_FALLBACK = ['固定支出', '日常开支', '意外支出'] as const

/** 短标签 → 长标签（与 `vestry.ledger.tag_query` 一致）. */
const SHORT_TO_LONG: Record<string, string> = {
  日常: '日常开支',
  固定: '固定支出',
  意外: '意外支出',
}

export function longBusinessTagLabel(tag: string): string {
  return SHORT_TO_LONG[tag] ?? tag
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
