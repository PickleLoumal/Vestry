import type { AppIconComponent } from '@/components/icons/AppIcons'
import {
  Archive,
  Banknote,
  BookOpen,
  Circle,
  CreditCard,
  ForkKnife,
  Gift,
  Heart,
  HelpCircle,
  Home,
  Plane,
  Shirt,
  ShoppingBag,
  Smartphone,
  TrainFront,
  Users,
  Wallet,
} from '@/components/icons/AppIcons'
import type { CategoryOption, TransactionType } from './types'

/**
 * Ledger-side category kind for UI grouping: **only** API `type` / `category_type`
 * (`income` | `expense`). Invalid/missing values return `null` (excluded from both columns).
 */
export function normalizeCategoryLedgerType(c: {
  type?: string | null
  category_type?: string | null
}): 'income' | 'expense' | null {
  const raw = String(c.type ?? c.category_type ?? '')
    .trim()
    .toLowerCase()
  if (raw === 'income') return 'income'
  if (raw === 'expense') return 'expense'
  return null
}

/** Default display for category icons (1.25px stroke, 20px size, absolute stroke). */
export const CATEGORY_ICON_DISPLAY = {
  size: 20,
  strokeWidth: 1.25,
  absoluteStrokeWidth: true,
} as const

export type CategoryIcon = AppIconComponent

/** @deprecated Renamed for legacy imports; same as `CategoryIcon`. */
export type RadixIcon = CategoryIcon

export const CATEGORY_ICON_MAP: Record<string, CategoryIcon> = {
  身体: Heart,
  购物: ShoppingBag,
  'App 订阅': CreditCard,
  餐饮: ForkKnife,
  旅行: Plane,
  住房: Home,
  交通: TrainFront,
  礼物: Gift,
  社交: Users,
  红包: Wallet,
  工资: Banknote,
  收入: Archive,
  学习: BookOpen,
}

const CATEGORY_ICON_RULES: Array<{ keywords: string[]; icon: CategoryIcon }> = [
  { keywords: ['订阅', 'app', '软件', 'software', 'internet', 'mobile'], icon: Smartphone },
  {
    keywords: ['餐饮', '早餐', '午餐', '晚餐', '咖啡', 'dining', 'coffee', 'groceries'],
    icon: ForkKnife,
  },
  { keywords: ['旅行', '娱乐', '影音', 'travel', 'entertainment'], icon: Plane },
  { keywords: ['交通', '通勤', '出行', 'transport'], icon: TrainFront },
  { keywords: ['身体', '健康', 'healthcare'], icon: Heart },
  { keywords: ['健身', '运动', 'fitness'], icon: Heart },
  { keywords: ['医疗', '诊所', 'clinic', 'pharmacy'], icon: Heart },
  { keywords: ['购物', '生活', '服饰', '美容', 'shopping', 'personal care'], icon: ShoppingBag },
  { keywords: ['住房', '房租', '家', 'rent', 'utilities'], icon: Home },
  { keywords: ['社交', '朋友'], icon: Users },
  { keywords: ['礼物', 'gifts'], icon: Gift },
  { keywords: ['红包', '奖励', '奖赏'], icon: Wallet },
  { keywords: ['工资', '收入', '现金', 'salary', 'side project'], icon: Banknote },
  { keywords: ['学习', '课程', '书'], icon: BookOpen },
  { keywords: ['服饰'], icon: Shirt },
  { keywords: ['loan payment'], icon: CreditCard },
]

export function getCategoryIcon(label?: string | null): CategoryIcon {
  const normalized = (label ?? '').trim()
  if (!normalized) return Circle
  if (normalized in CATEGORY_ICON_MAP) return CATEGORY_ICON_MAP[normalized]

  const lower = normalized.toLowerCase()
  const matched = CATEGORY_ICON_RULES.find(({ keywords }) =>
    keywords.some((keyword) => lower.includes(keyword.toLowerCase()))
  )
  return matched?.icon ?? HelpCircle
}

export function splitCategoryPath(
  categoryPath?: string | null
): { parent: string; child: string | null } | null {
  const normalized = (categoryPath ?? '').trim()
  if (!normalized) return null
  const parts = normalized
    .split('/')
    .map((part) => part.trim())
    .filter(Boolean)
  if (parts.length === 0) return null
  if (parts.length === 1) {
    return { parent: parts[0], child: null }
  }
  return {
    parent: parts[0],
    child: parts.slice(1).join(' / '),
  }
}

export function buildCategoryTree(
  categories: CategoryOption[],
  transactionType: TransactionType
): {
  parentCategories: CategoryOption[]
  subcategoryMap: Map<string, CategoryOption[]>
  categoryById: Map<string, CategoryOption>
} {
  const expectedType = transactionType === 'income' ? 'income' : 'expense'
  const filtered = categories
    .filter(
      (cat) =>
        normalizeCategoryLedgerType(cat) === expectedType &&
        (expectedType !== 'expense' || cat.is_budgetable !== false)
    )
    .sort((a, b) => (a.full_path ?? a.name).localeCompare(b.full_path ?? b.name, 'zh-Hans'))

  const categoryById = new Map(filtered.map((cat) => [cat.id, cat]))
  const subcategoryMap = new Map<string, CategoryOption[]>()

  filtered.forEach((cat) => {
    if (!cat.parent_id) return
    const siblings = subcategoryMap.get(cat.parent_id) ?? []
    siblings.push(cat)
    subcategoryMap.set(cat.parent_id, siblings)
  })

  return {
    parentCategories: filtered.filter((cat) => !cat.parent_id),
    subcategoryMap,
    categoryById,
  }
}

export function resolveActiveParentCategoryId(
  categoryId: string,
  categoryById: Map<string, CategoryOption>
): string {
  const category = categoryById.get(categoryId)
  if (!category) return ''
  return category.parent_id ?? category.id
}
