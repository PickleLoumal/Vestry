import { BudgetTag } from '@/shared/api/generated/model/budgetTag'

export const BUDGET_TAGS: string[] = Object.values(BudgetTag)

export function shortBusinessTagLabel(tag: string): string {
  return BUDGET_TAGS.includes(tag) ? tag.replace(/ Expenses$/, '') : tag
}

export function transactionRequiresBudgetTag(type: string): boolean {
  return type === 'expense'
}

export function resolveFormTagFromTags(tags?: string[]): string {
  return tags?.find((tag) => BUDGET_TAGS.includes(tag)) ?? ''
}

export function mergeFormTagsForUpdate(tags: string[] | undefined, budgetTag: string): string[] {
  const labels = (tags ?? []).filter((tag) => !BUDGET_TAGS.includes(tag))
  return budgetTag ? [...labels, budgetTag] : labels
}
