import {
  ArchiveIcon,
  BackpackIcon,
  CircleIcon,
  CookieIcon,
  DrawingPinFilledIcon,
  HeartFilledIcon,
  HomeIcon,
  IdCardIcon,
  MobileIcon,
  PaperPlaneIcon,
  PersonIcon,
  QuestionMarkCircledIcon,
  ReaderIcon,
  RocketIcon,
  SewingPinFilledIcon,
  StarFilledIcon,
} from '@radix-ui/react-icons'
import type { ForwardRefExoticComponent, RefAttributes, SVGProps } from 'react'
import type { CategoryOption, TransactionType } from './types'

export type RadixIcon = ForwardRefExoticComponent<
  SVGProps<SVGSVGElement> & RefAttributes<SVGSVGElement>
>

export const CATEGORY_ICON_MAP: Record<string, RadixIcon> = {
  身体: HeartFilledIcon,
  购物: BackpackIcon,
  'App 订阅': MobileIcon,
  餐饮: CookieIcon,
  旅行: PaperPlaneIcon,
  住房: HomeIcon,
  交通: RocketIcon,
  礼物: StarFilledIcon,
  社交: PersonIcon,
  红包: DrawingPinFilledIcon,
  工资: IdCardIcon,
  收入: ArchiveIcon,
  学习: ReaderIcon,
}

const CATEGORY_ICON_RULES: Array<{ keywords: string[]; icon: RadixIcon }> = [
  { keywords: ['订阅', 'app', '软件'], icon: MobileIcon },
  { keywords: ['餐饮', '早餐', '午餐', '晚餐', '咖啡'], icon: CookieIcon },
  { keywords: ['旅行', '娱乐', '影音'], icon: PaperPlaneIcon },
  { keywords: ['交通', '通勤', '出行'], icon: RocketIcon },
  { keywords: ['身体', '健康'], icon: HeartFilledIcon },
  { keywords: ['健身', '运动'], icon: HeartFilledIcon },
  { keywords: ['医疗', '诊所'], icon: HeartFilledIcon },
  { keywords: ['购物', '生活', '服饰', '美容'], icon: BackpackIcon },
  { keywords: ['住房', '房租', '家'], icon: HomeIcon },
  { keywords: ['社交', '朋友'], icon: PersonIcon },
  { keywords: ['礼物'], icon: StarFilledIcon },
  { keywords: ['红包', '奖励'], icon: DrawingPinFilledIcon },
  { keywords: ['工资', '收入', '现金'], icon: IdCardIcon },
  { keywords: ['学习', '课程', '书'], icon: ReaderIcon },
  { keywords: ['服饰'], icon: SewingPinFilledIcon },
]

export function getCategoryIcon(label?: string | null): RadixIcon {
  const normalized = (label ?? '').trim()
  if (!normalized) return CircleIcon
  if (normalized in CATEGORY_ICON_MAP) return CATEGORY_ICON_MAP[normalized]

  const lower = normalized.toLowerCase()
  const matched = CATEGORY_ICON_RULES.find(({ keywords }) =>
    keywords.some((keyword) => lower.includes(keyword.toLowerCase()))
  )
  return matched?.icon ?? QuestionMarkCircledIcon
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
