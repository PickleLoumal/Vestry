import type { CategoryRecord, CategoryTreeNode, CategoryType } from './types'

export const CATEGORY_COLORS = [
  '#5E6AD2',
  '#26B5CE',
  '#4CB782',
  '#F2C94C',
  '#F2994A',
  '#EB5757',
  '#BB87FC',
  '#95A2B3',
  '#0F172A',
  '#EC4899',
] as const

export function defaultColorForName(name: string): string {
  let hash = 0
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0
  }
  return CATEGORY_COLORS[hash % CATEGORY_COLORS.length]
}

function nearestRootId(item: CategoryRecord, byId: Map<string, CategoryRecord>): string | null {
  let cursor: CategoryRecord | undefined = item
  const visited = new Set<string>()
  while (cursor?.parent_id) {
    if (visited.has(cursor.id)) return null
    visited.add(cursor.id)
    const parent = byId.get(cursor.parent_id)
    if (!parent) return null
    if (!parent.parent_id) return parent.id
    cursor = parent
  }
  return null
}

export function buildCategoryTree(items: CategoryRecord[]): CategoryTreeNode[] {
  const byId = new Map(items.map((item) => [item.id, item]))
  const childrenByRoot = new Map<string, CategoryRecord[]>()
  const orphanLeaves: CategoryRecord[] = []

  for (const item of items) {
    if (!item.parent_id) continue
    const rootId = nearestRootId(item, byId)
    if (!rootId) {
      orphanLeaves.push(item)
      continue
    }
    const list = childrenByRoot.get(rootId) ?? []
    list.push(item)
    childrenByRoot.set(rootId, list)
  }

  const roots = items
    .filter((item) => !item.parent_id)
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.name.localeCompare(b.name))

  const nodes: CategoryTreeNode[] = roots.map((root) => {
    const children = [...(childrenByRoot.get(root.id) ?? [])].sort(
      (a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.name.localeCompare(b.name)
    )
    return {
      ...root,
      children,
      isGroup: children.length > 0,
    }
  })

  for (const orphan of orphanLeaves) {
    nodes.push({
      ...orphan,
      children: [],
      isGroup: false,
    })
  }

  return nodes
}

export function filterCategoryTree(
  nodes: CategoryTreeNode[],
  opts: { query: string; type: 'all' | CategoryType }
): CategoryTreeNode[] {
  const q = opts.query.trim().toLocaleLowerCase()

  return nodes
    .map((node) => {
      if (opts.type !== 'all' && node.type !== opts.type) return null

      const typeFilteredChildren = node.children.filter(
        (child) => opts.type === 'all' || child.type === opts.type
      )

      if (!q) {
        return {
          ...node,
          children: typeFilteredChildren,
          isGroup: typeFilteredChildren.length > 0,
        }
      }

      const children = typeFilteredChildren.filter(
        (child) =>
          child.name.toLocaleLowerCase().includes(q) ||
          (child.notes ?? '').toLocaleLowerCase().includes(q)
      )
      const selfMatch =
        node.name.toLocaleLowerCase().includes(q) ||
        (node.notes ?? '').toLocaleLowerCase().includes(q)

      if (!selfMatch && children.length === 0) return null

      return {
        ...node,
        children: selfMatch ? typeFilteredChildren : children,
        isGroup: (selfMatch ? typeFilteredChildren : children).length > 0,
      }
    })
    .filter((node): node is CategoryTreeNode => node !== null)
}

export function toggleCategoryTreeSelection(
  selectedIds: Set<string>,
  nodes: CategoryTreeNode[],
  id: string
): Set<string> {
  const node = nodes.find((candidate) => candidate.id === id)
  const targetIds = node ? [node.id, ...node.children.map((child) => child.id)] : [id]
  const allSelected = targetIds.every((targetId) => selectedIds.has(targetId))
  const next = new Set(selectedIds)

  for (const targetId of targetIds) {
    if (allSelected) next.delete(targetId)
    else next.add(targetId)
  }

  return next
}

export function formatRelativeApplied(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const diffMs = Date.now() - date.getTime()
  const hours = Math.max(0, Math.round(diffMs / 3_600_000))
  if (hours < 1) return 'just now'
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.round(hours / 24)
  if (days < 30) return `${days} day${days === 1 ? '' : 's'} ago`
  const months = Math.round(days / 30)
  if (months < 12) return `${months} month${months === 1 ? '' : 's'} ago`
  return date.toLocaleDateString('en-US', { month: 'short', year: 'numeric' })
}

export function formatCreated(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString('en-US', { month: 'short', year: 'numeric' })
}
