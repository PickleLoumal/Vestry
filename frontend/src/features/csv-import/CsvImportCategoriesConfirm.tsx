import { CategoryTreeBranch, CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import {
  ArrowDown01Icon,
  ArrowLeft01Icon,
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Skeleton } from '@/components/ui/skeleton'
import { CategoryBulkBar } from '@/features/categories/CategoryBulkBar'
import { CategoryTreeTable } from '@/features/categories/CategoryTreeTable'
import {
  buildCategoryTree,
  defaultColorForName,
  toggleCategoryTreeSelection,
} from '@/features/categories/categoryTree'
import type { CategoryRecord, CategoryType } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { CheckmarkCircle01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useMemo, useState } from 'react'
import { CsvImportConfirmPill, csvImportCountLabel } from './CsvImportConfirmPill'
import { listCsvImportCategoryStrategies } from './api'
import type {
  CsvImportCategoryStrategy,
  CsvImportCategoryStrategyNode,
  CsvImportCategoryTreeNode,
  CsvImportEntityMatch,
  CsvImportSession,
} from './types'
import '../onboarding/onboarding-typography.css'

interface EditableCategoryNode {
  id: string
  name: string
  /** Name the node had when the tree was built; renames clear the ledger link. */
  originalName: string
  categoryType: CategoryType
  entityId: string | null
  sourceValues: string[]
  notes: string | null
  color: string | null
  /** CSV rows tagged with this node (own rows only; parents also roll up children). */
  transactionCount: number
  children: EditableCategoryNode[]
}

let nodeIdCounter = 0
function nextNodeId(): string {
  nodeIdCounter += 1
  return `csv-category-node-${nodeIdCounter}`
}

function makeNode(
  name: string,
  categoryType: CategoryType,
  overrides?: Partial<EditableCategoryNode>
): EditableCategoryNode {
  return {
    id: nextNodeId(),
    name,
    originalName: name,
    categoryType,
    entityId: null,
    sourceValues: [],
    notes: null,
    color: null,
    transactionCount: 0,
    children: [],
    ...overrides,
  }
}

function matchCategoryType(match: CsvImportEntityMatch): CategoryType {
  return match.entity_type === 'income' ? 'income' : 'expense'
}

export function buildCsvCategoryTree(matches: CsvImportEntityMatch[]): EditableCategoryNode[] {
  const roots: EditableCategoryNode[] = []
  for (const match of matches) {
    const path = match.path?.length ? match.path : [match.source_value]
    const categoryType = matchCategoryType(match)
    let siblings = roots
    let node: EditableCategoryNode | null = null
    for (const segment of path) {
      const name = segment.trim()
      if (!name) continue
      let existing = siblings.find(
        (item) =>
          item.name.toLocaleLowerCase() === name.toLocaleLowerCase() &&
          item.categoryType === categoryType
      )
      if (!existing) {
        existing = makeNode(name, categoryType)
        siblings.push(existing)
      }
      node = existing
      siblings = existing.children
    }
    if (node) {
      node.sourceValues = Array.from(new Set([...node.sourceValues, match.source_value]))
      if (match.resolution === 'reuse' && match.entity_id) node.entityId = match.entity_id
      node.transactionCount += Math.max(0, match.transaction_count ?? 0)
    }
  }
  return roots
}

function strategyNodeToEditable(node: CsvImportCategoryStrategyNode): EditableCategoryNode {
  return makeNode(node.name, node.category_type, {
    children: node.children.map(strategyNodeToEditable),
  })
}

function editableNodeToStrategy(node: EditableCategoryNode): CsvImportCategoryStrategyNode {
  return {
    name: node.name,
    category_type: node.categoryType,
    children: node.children.map(editableNodeToStrategy),
  }
}

function strategyCategoryCount(nodes: CsvImportCategoryStrategyNode[]): number {
  return nodes.reduce((count, node) => count + 1 + strategyCategoryCount(node.children), 0)
}

export function toCategoryRequestTree(nodes: EditableCategoryNode[]): CsvImportCategoryTreeNode[] {
  return nodes.map((node) => ({
    name: node.name.trim(),
    category_type: node.categoryType,
    // A rename means the user wants a different category than the matched one.
    entity_id: node.name.trim() === node.originalName ? node.entityId : null,
    source_values: node.sourceValues,
    children: toCategoryRequestTree(node.children),
  }))
}

function mapNodes(
  nodes: EditableCategoryNode[],
  transform: (node: EditableCategoryNode) => EditableCategoryNode
): EditableCategoryNode[] {
  return nodes.map((node) => transform({ ...node, children: mapNodes(node.children, transform) }))
}

function findNode(nodes: EditableCategoryNode[], id: string): EditableCategoryNode | null {
  for (const node of nodes) {
    if (node.id === id) return node
    const found = findNode(node.children, id)
    if (found) return found
  }
  return null
}

function removeNode(nodes: EditableCategoryNode[], id: string): EditableCategoryNode[] {
  return nodes.flatMap((node) => {
    if (node.id === id) return []
    return [{ ...node, children: removeNode(node.children, id) }]
  })
}

function collectIds(node: EditableCategoryNode): string[] {
  return [node.id, ...node.children.flatMap(collectIds)]
}

function hasEmptyName(nodes: EditableCategoryNode[]): boolean {
  return nodes.some((node) => !node.name.trim() || hasEmptyName(node.children))
}

export function moveCategoryNode(
  nodes: EditableCategoryNode[],
  id: string,
  newParentId: string | null
): EditableCategoryNode[] {
  const node = findNode(nodes, id)
  if (!node) return nodes
  if (newParentId && collectIds(node).includes(newParentId)) return nodes
  const without = removeNode(nodes, id)
  if (!newParentId) return [...without, node]
  let attached = false
  const attach = (candidates: EditableCategoryNode[]): EditableCategoryNode[] =>
    candidates.map((candidate) => {
      if (candidate.id === newParentId) {
        attached = true
        return { ...candidate, children: [...candidate.children, node] }
      }
      return { ...candidate, children: attach(candidate.children) }
    })
  const next = attach(without)
  return attached ? next : nodes
}

function subtreeTransactionCount(node: EditableCategoryNode): number {
  return (
    node.transactionCount +
    node.children.reduce((sum, child) => sum + subtreeTransactionCount(child), 0)
  )
}

/** Flatten editable nodes into draft CategoryRecords for the real table. */
function toDraftRecords(
  nodes: EditableCategoryNode[],
  parent: EditableCategoryNode | null = null
): CategoryRecord[] {
  return nodes.flatMap((node) => {
    const record: CategoryRecord = {
      id: node.id,
      name: node.name,
      type: node.categoryType,
      parent_id: parent?.id ?? null,
      full_path: parent ? `${parent.name} / ${node.name}` : node.name,
      depth: parent ? 1 : 0,
      is_leaf: node.children.length === 0,
      notes: node.notes,
      color: node.color ?? defaultColorForName(node.name || 'Category'),
      // Groups show the rolled-up CSV row count for the subtree.
      transaction_count: subtreeTransactionCount(node),
    }
    return [record, ...toDraftRecords(node.children, node)]
  })
}

function CategoryTypeSection({
  label,
  records,
  selectedIds,
  onToggleSelect,
  onToggleSelectAll,
  onPatch,
  onDelete,
}: {
  label: string
  records: CategoryRecord[]
  selectedIds: Set<string>
  onToggleSelect: (id: string) => void
  onToggleSelectAll: (ids: string[]) => void
  onPatch: (
    id: string,
    patch: {
      name?: string
      notes?: string | null
      color?: string | null
      parent_id?: string | null
    }
  ) => Promise<void>
  onDelete: (item: CategoryRecord) => void
}) {
  const nodes = useMemo(() => buildCategoryTree(records), [records])
  const roots = useMemo(() => records.filter((record) => !record.parent_id), [records])
  if (nodes.length === 0) return null
  return (
    <section className="mt-8" aria-label={`${label} categories`}>
      <h3 className="text-sm font-medium tracking-[-0.01em] text-foreground">{label}</h3>
      <div className="-ml-[72px] -mr-16 w-[calc(100%+8.5rem)] min-w-0 overflow-x-auto pl-[72px] pr-16">
        <CategoryTreeTable
          mode="import-draft"
          nodes={nodes}
          selectedIds={selectedIds}
          onToggleSelect={onToggleSelect}
          onToggleSelectAll={onToggleSelectAll}
          onPatch={onPatch}
          onDelete={onDelete}
          roots={roots}
        />
      </div>
    </section>
  )
}

function StrategyPreviewTree({
  nodes,
  onboarding = false,
}: {
  nodes: CsvImportCategoryStrategyNode[]
  onboarding?: boolean
}) {
  return (
    <div role="tree" aria-label="Strategy preview" className="space-y-1.5">
      {nodes.map((node, index) => (
        <CategoryTreeBranch
          key={`${node.name}-${node.category_type}`}
          node={node}
          getNodeId={(item) => `${item.name}:${item.category_type}`}
          getChildren={(item) => item.children}
          isLast={index === nodes.length - 1}
          renderNode={(item, depth) => (
            <div
              className={cn(
                'flex min-h-6 items-center gap-2 text-strong',
                onboarding ? 'onboarding-detail' : 'text-[12px]'
              )}
            >
              <span className="flex size-4 shrink-0 items-center justify-center">
                <CategoryTreeMarker
                  color={defaultColorForName(item.name)}
                  group={depth === 0 && item.children.length > 0}
                />
              </span>
              <span
                className={cn(
                  'min-w-0 text-foreground',
                  onboarding ? 'break-words font-normal' : 'truncate font-medium'
                )}
              >
                {item.name}
              </span>
            </div>
          )}
        />
      ))}
    </div>
  )
}

export interface CsvImportCategoriesConfirmProps {
  session: Pick<CsvImportSession, 'id' | 'category_matches'>
  pending: boolean
  error: string | null
  strategiesOverride?: CsvImportCategoryStrategy[]
  initialStrategy?: CsvImportCategoryStrategy
  onStrategySelect?: (strategy: CsvImportCategoryStrategy) => void
  strategyContext?: 'csv' | 'blank'
  strategyActionLabel?: string
  appearance?: 'workspace' | 'onboarding'
  onBack?: () => void
  onConfirm: (payload: {
    source: 'csv' | 'strategy'
    strategyId: string | null
    tree: CsvImportCategoryTreeNode[]
  }) => void
}

export function CsvImportCategoriesConfirm({
  session,
  pending,
  error,
  strategiesOverride,
  initialStrategy,
  onStrategySelect,
  strategyContext = 'csv',
  strategyActionLabel = 'Confirm categories',
  appearance = 'workspace',
  onBack,
  onConfirm,
}: CsvImportCategoriesConfirmProps) {
  const reduceMotion = useReducedMotion()
  const csvMatches = session.category_matches ?? []
  const csvMode = csvMatches.length > 0

  const [tree, setTree] = useState<EditableCategoryNode[]>(() =>
    csvMode
      ? buildCsvCategoryTree(csvMatches)
      : (initialStrategy?.tree.map(strategyNodeToEditable) ?? [])
  )
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [strategies, setStrategies] = useState<CsvImportCategoryStrategy[] | null>(
    strategiesOverride ?? null
  )
  const [strategiesError, setStrategiesError] = useState<string | null>(null)
  const [expandedStrategyId, setExpandedStrategyId] = useState<string | null>(null)
  const [selectedStrategyId, setSelectedStrategyId] = useState<string | null>(
    csvMode ? null : (initialStrategy?.id ?? null)
  )
  const [hoveredStrategyId, setHoveredStrategyId] = useState<string | null>(null)
  const [focusedStrategyId, setFocusedStrategyId] = useState<string | null>(null)
  const previewStrategyId = hoveredStrategyId ?? focusedStrategyId ?? selectedStrategyId
  const previewStrategy = strategies?.find((strategy) => strategy.id === previewStrategyId)

  useEffect(() => {
    if (csvMode) return
    if (strategiesOverride) {
      setStrategies(strategiesOverride)
      return
    }
    const controller = new AbortController()
    setStrategiesError(null)
    listCsvImportCategoryStrategies(session.id, controller.signal)
      .then(setStrategies)
      .catch((requestError: unknown) => {
        if (controller.signal.aborted) return
        setStrategiesError(
          requestError instanceof Error
            ? requestError.message
            : 'Unable to load category suggestions'
        )
      })
    return () => controller.abort()
  }, [csvMode, session.id, strategiesOverride])

  const expenseRecords = useMemo(
    () => toDraftRecords(tree.filter((node) => node.categoryType === 'expense')),
    [tree]
  )
  const incomeRecords = useMemo(
    () => toDraftRecords(tree.filter((node) => node.categoryType === 'income')),
    [tree]
  )
  const allTableNodes = useMemo(
    () => [...buildCategoryTree(expenseRecords), ...buildCategoryTree(incomeRecords)],
    [expenseRecords, incomeRecords]
  )
  const roots = useMemo(
    () => [...expenseRecords, ...incomeRecords].filter((record) => !record.parent_id),
    [expenseRecords, incomeRecords]
  )

  const handlePatch = async (
    id: string,
    patch: {
      name?: string
      notes?: string | null
      color?: string | null
      parent_id?: string | null
    }
  ) => {
    if (patch.parent_id !== undefined) {
      setTree((current) => moveCategoryNode(current, id, patch.parent_id ?? null))
    }
    if (patch.name !== undefined || patch.notes !== undefined || patch.color !== undefined) {
      setTree((current) =>
        mapNodes(current, (node) =>
          node.id === id
            ? {
                ...node,
                ...(patch.name !== undefined ? { name: patch.name } : {}),
                ...(patch.notes !== undefined ? { notes: patch.notes } : {}),
                ...(patch.color !== undefined ? { color: patch.color } : {}),
              }
            : node
        )
      )
    }
  }

  const handleDelete = (item: CategoryRecord) => {
    setTree((current) => removeNode(current, item.id))
    setSelectedIds((current) => {
      if (!current.has(item.id)) return current
      const next = new Set(current)
      next.delete(item.id)
      return next
    })
  }

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => toggleCategoryTreeSelection(prev, allTableNodes, id))
  }

  const toggleSelectAll = (ids: string[]) => {
    setSelectedIds((prev) => {
      const allSelected = ids.length > 0 && ids.every((id) => prev.has(id))
      if (allSelected) return new Set()
      return new Set(ids)
    })
  }

  const handleBulkDelete = () => {
    const ids = [...selectedIds]
    if (ids.length === 0) return
    setTree((current) => ids.reduce((next, id) => removeNode(next, id), current))
    setSelectedIds(new Set())
  }

  const handleBulkChangeGroup = (parentId: string | null) => {
    const ids = [...selectedIds]
    if (ids.length === 0) return
    setTree((current) => {
      let next = current
      for (const id of ids) {
        const node = findNode(next, id)
        if (!node) continue
        if (parentId) {
          const parent = findNode(next, parentId)
          if (!parent || parent.categoryType !== node.categoryType) continue
          // Groups cannot nest under another group in this draft editor.
          if (node.children.length > 0) continue
        }
        next = moveCategoryNode(next, id, parentId)
      }
      return next
    })
  }

  const handleSelectStrategy = (strategy: CsvImportCategoryStrategy) => {
    setSelectedStrategyId(strategy.id)
    setTree(strategy.tree.map(strategyNodeToEditable))
    setSelectedIds(new Set())
    onStrategySelect?.(strategy)
  }

  const canConfirm = csvMode
    ? tree.length > 0 && !hasEmptyName(tree)
    : Boolean(selectedStrategyId) && tree.length > 0 && !hasEmptyName(tree)

  const handleConfirm = () => {
    onConfirm({
      source: csvMode ? 'csv' : 'strategy',
      strategyId: csvMode ? null : selectedStrategyId,
      tree: toCategoryRequestTree(tree),
    })
  }

  const treeSections = (
    <>
      <CategoryTypeSection
        label="Expense"
        records={expenseRecords}
        selectedIds={selectedIds}
        onToggleSelect={toggleSelect}
        onToggleSelectAll={toggleSelectAll}
        onPatch={handlePatch}
        onDelete={handleDelete}
      />
      <CategoryTypeSection
        label="Income"
        records={incomeRecords}
        selectedIds={selectedIds}
        onToggleSelect={toggleSelect}
        onToggleSelectAll={toggleSelectAll}
        onPatch={handlePatch}
        onDelete={handleDelete}
      />
    </>
  )

  if (appearance === 'onboarding') {
    return (
      <div
        className="onboarding-typography mx-auto grid w-full grid-cols-1 items-center gap-y-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)_minmax(0,1fr)]"
        data-testid="csv-categories-confirm"
      >
        <div className="mx-auto w-full min-w-0 max-w-sm lg:col-start-2 lg:row-start-1">
          <div className="mb-6">
            <h2 className="onboarding-title text-foreground">
              {csvMode ? 'Review your categories' : 'Choose a category template'}
            </h2>
            <p className="onboarding-detail mt-2 text-muted-foreground">
              {csvMode
                ? 'We matched these categories from your file. You can refine them later.'
                : 'Choose a ready-made setup. You can change it later.'}
            </p>
          </div>

          {csvMode ? (
            <div className="max-h-64 overflow-y-auto rounded-[14px] border border-border bg-background px-4 py-3 scrollbar-hide">
              <StrategyPreviewTree nodes={tree.map(editableNodeToStrategy)} onboarding />
            </div>
          ) : strategies === null ? (
            <div className="grid grid-cols-1 gap-2" data-testid="csv-strategies-skeleton">
              {[0, 1].map((item) => (
                <Skeleton key={item} className="h-14 rounded-[12px]" />
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2" aria-label="Suggested category strategies">
              {strategies.map((strategy) => {
                const selected = selectedStrategyId === strategy.id
                return (
                  <button
                    key={strategy.id}
                    type="button"
                    disabled={pending}
                    aria-pressed={selected}
                    onClick={() => handleSelectStrategy(strategy)}
                    onMouseEnter={() => setHoveredStrategyId(strategy.id)}
                    onMouseLeave={() => setHoveredStrategyId(null)}
                    onFocus={() => setFocusedStrategyId(strategy.id)}
                    onBlur={() => setFocusedStrategyId(null)}
                    className={cn(
                      'flex min-h-14 w-full items-center gap-3 rounded-[12px] border border-border/60 bg-background px-3 py-2.5 text-left outline-none transition-[background-color,transform] hover:bg-surface-soft active:scale-[0.99] focus-visible:bg-surface-soft',
                      selected && 'bg-surface-soft'
                    )}
                  >
                    <span
                      className="flex size-4 items-center justify-center rounded-full border border-subtle"
                      aria-hidden
                    >
                      {selected ? <span className="size-2.5 rounded-full bg-inverse" /> : null}
                    </span>
                    <span className="onboarding-detail min-w-0 flex-1 truncate text-foreground">
                      {strategy.name}
                    </span>
                    <span className="onboarding-detail shrink-0 text-muted-foreground">
                      {strategyCategoryCount(strategy.tree)} categories
                    </span>
                  </button>
                )
              })}
            </div>
          )}

          {error || strategiesError ? (
            <p role="alert" className="onboarding-detail mt-3 text-red-ink">
              {error ?? strategiesError}
            </p>
          ) : null}

          <div className="mt-6 flex items-center justify-between">
            {onBack ? (
              <Button type="button" variant="ghost" className="-ml-2" onClick={onBack}>
                <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
                Back
              </Button>
            ) : (
              <span />
            )}
            <Button type="button" disabled={pending || !canConfirm} onClick={handleConfirm}>
              {strategyActionLabel}
            </Button>
          </div>
        </div>
        {!csvMode && previewStrategy ? (
          <aside
            aria-label="Template preview"
            className="mx-auto w-full min-w-0 max-w-sm lg:col-start-3 lg:row-start-1 lg:ml-[26%] lg:mr-0 lg:max-h-[calc(100dvh-14rem)] lg:w-[68%] lg:max-w-[22rem] lg:overflow-y-auto"
          >
            <motion.div
              key={previewStrategy.id}
              initial={reduceMotion ? false : { opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: reduceMotion ? 0 : 0.32, ease: [0.22, 1, 0.36, 1] }}
            >
              <h3 className="onboarding-label mb-5 text-foreground">{previewStrategy.name}</h3>
              <StrategyPreviewTree nodes={previewStrategy.tree} onboarding />
            </motion.div>
          </aside>
        ) : null}
      </div>
    )
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col" data-testid="csv-categories-confirm">
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-8 pb-24 lg:px-8">
        <div className="mx-auto w-full max-w-4xl">
          <p className="onboarding-detail text-muted-foreground">Step 2 of 2 · Categories</p>
          {csvMode ? (
            <>
              <h2 className="onboarding-title mt-1 text-foreground">Confirm your category tree</h2>
              <p className="onboarding-copy mt-2 text-muted-foreground">
                This tree was read from the category column in your file. Rename, recolor, or
                regroup anything before it is created in your ledger.
              </p>
              {treeSections}
            </>
          ) : (
            <>
              <h2 className="onboarding-title mt-1 text-foreground">
                {strategyContext === 'blank'
                  ? 'Choose a category template'
                  : 'Pick a category setup'}
              </h2>
              <p className="onboarding-copy mt-2 text-muted-foreground">
                {strategyContext === 'blank'
                  ? 'Start with a ready-made category tree. You can rename anything before using it.'
                  : 'This file has no category column, so transactions arrive uncategorized. Start from one of these suggested trees — you can rename anything before confirming.'}
              </p>

              {strategiesError ? (
                <p role="alert" className="mt-6 text-xs text-red-ink">
                  {strategiesError}
                </p>
              ) : strategies === null ? (
                <div className="mt-6 space-y-3" data-testid="csv-strategies-skeleton">
                  {[0, 1].map((item) => (
                    <Skeleton key={item} className="h-16 w-full rounded-xl" />
                  ))}
                </div>
              ) : (
                <ul className="mt-6 space-y-3" aria-label="Suggested category strategies">
                  {strategies.map((strategy) => {
                    const selected = selectedStrategyId === strategy.id
                    const expanded = expandedStrategyId === strategy.id
                    return (
                      <li
                        key={strategy.id}
                        className={cn(
                          'rounded-xl border bg-background px-4 py-3 transition-colors',
                          selected ? 'border-foreground' : 'border-border'
                        )}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <button
                            type="button"
                            disabled={pending}
                            onClick={() => handleSelectStrategy(strategy)}
                            aria-pressed={selected}
                            className="min-w-0 flex-1 text-left"
                          >
                            <p className="text-[13px] font-medium text-foreground">{strategy.name}</p>
                            <p className="mt-1 text-[11px] leading-4 text-muted-foreground">
                              {strategy.description}
                            </p>
                          </button>
                          <button
                            type="button"
                            aria-expanded={expanded}
                            aria-label={`${expanded ? 'Hide' : 'Preview'} ${strategy.name} tree`}
                            onClick={() => setExpandedStrategyId(expanded ? null : strategy.id)}
                            className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-md text-subtle transition-colors hover:bg-muted hover:text-strong"
                          >
                            <HugeiconsIcon
                              icon={expanded ? ArrowDown01Icon : ArrowRight01Icon}
                              size={13}
                              strokeWidth={1.8}
                              aria-hidden
                            />
                          </button>
                        </div>
                        {expanded ? (
                          <div className="mt-3 border-t border-border-soft pt-3">
                            <StrategyPreviewTree nodes={strategy.tree} />
                          </div>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              )}

              {selectedStrategyId && tree.length > 0 ? treeSections : null}
            </>
          )}

          {error ? (
            <p role="alert" className="mt-4 text-xs text-red-ink">
              {error}
            </p>
          ) : null}
        </div>
      </div>

      <CategoryBulkBar
        selectedCount={selectedIds.size}
        roots={roots}
        busy={pending}
        className="bottom-20"
        onClear={() => setSelectedIds(new Set())}
        onDelete={handleBulkDelete}
        onChangeGroup={handleBulkChangeGroup}
      />

      <CsvImportConfirmPill
        countIcon={CheckmarkCircle01Icon}
        countLabel={csvImportCountLabel(
          expenseRecords.length + incomeRecords.length,
          'category',
          'categories'
        )}
        actionLabel={strategyActionLabel}
        disabled={pending || !canConfirm}
        onAction={handleConfirm}
        secondaryAction={
          onBack
            ? {
                label: 'Back',
                disabled: pending,
                onClick: onBack,
              }
            : undefined
        }
      />
    </div>
  )
}
