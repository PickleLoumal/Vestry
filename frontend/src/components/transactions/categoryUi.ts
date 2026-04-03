import type { LucideIcon } from 'lucide-react'
import {
  Banknote,
  Briefcase,
  CarFront,
  Circle,
  CircleHelp,
  Dumbbell,
  Gift,
  GraduationCap,
  HeartPulse,
  House,
  Shirt,
  ShoppingBag,
  Smartphone,
  Sparkles,
  Stethoscope,
  Users,
  UtensilsCrossed,
  Wallet,
} from 'lucide-react'
import type { CategoryOption, TransactionType } from './types'

export const CATEGORY_ICON_MAP: Record<string, LucideIcon> = {
  身体: HeartPulse,
  购物: ShoppingBag,
  'App 订阅': Smartphone,
  餐饮: UtensilsCrossed,
  旅行: Sparkles,
  住房: House,
  交通: CarFront,
  礼物: Gift,
  社交: Users,
  红包: Banknote,
  工资: Briefcase,
  收入: Wallet,
  学习: GraduationCap,
}

const CATEGORY_ICON_RULES: Array<{ keywords: string[]; icon: LucideIcon }> = [
  { keywords: ['订阅', 'app', '软件'], icon: Smartphone },
  { keywords: ['餐饮', '早餐', '午餐', '晚餐', '咖啡'], icon: UtensilsCrossed },
  { keywords: ['旅行', '娱乐', '影音'], icon: Sparkles },
  { keywords: ['交通', '通勤', '出行'], icon: CarFront },
  { keywords: ['身体', '健康'], icon: HeartPulse },
  { keywords: ['健身', '运动'], icon: Dumbbell },
  { keywords: ['医疗', '诊所'], icon: Stethoscope },
  { keywords: ['购物', '生活', '服饰', '美容'], icon: ShoppingBag },
  { keywords: ['住房', '房租', '家'], icon: House },
  { keywords: ['社交', '朋友'], icon: Users },
  { keywords: ['礼物'], icon: Gift },
  { keywords: ['红包', '奖励'], icon: Banknote },
  { keywords: ['工资', '收入', '现金'], icon: Wallet },
  { keywords: ['学习', '课程', '书'], icon: GraduationCap },
  { keywords: ['服饰'], icon: Shirt },
]

export function getCategoryIcon(label?: string | null): LucideIcon {
  const normalized = (label ?? '').trim()
  if (!normalized) return Circle
  if (normalized in CATEGORY_ICON_MAP) return CATEGORY_ICON_MAP[normalized]

  const lower = normalized.toLowerCase()
  const matched = CATEGORY_ICON_RULES.find(({ keywords }) =>
    keywords.some((keyword) => lower.includes(keyword.toLowerCase()))
  )
  return matched?.icon ?? CircleHelp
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
    .filter((cat) => !cat.type || cat.type === expectedType)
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
