export type CategoryType = 'income' | 'expense'

export type CategoryRecord = {
  id: string
  name: string
  type: CategoryType | string
  parent_id?: string | null
  full_path: string
  depth: number
  is_leaf: boolean
  is_budgetable?: boolean
  notes?: string | null
  icon_key?: string | null
  color?: string | null
  sort_order?: number
  created_at?: string | null
  transaction_count?: number
  last_applied_at?: string | null
}

export type CategoryListResult = {
  items: CategoryRecord[]
  total: number
}

export type CategoryCreateInput = {
  name: string
  category_type: CategoryType
  parent_id?: string | null
  notes?: string | null
  icon_key?: string | null
  color?: string | null
  sort_order?: number | null
}

export type CategoryUpdateInput = {
  name?: string
  category_type?: CategoryType
  parent_id?: string | null
  notes?: string | null
  icon_key?: string | null
  color?: string | null
  sort_order?: number | null
}

export type CategoryReorderItem = {
  id: string
  parent_id?: string | null
  sort_order: number
}

export type CategoryTreeNode = CategoryRecord & {
  children: CategoryRecord[]
  isGroup: boolean
}
