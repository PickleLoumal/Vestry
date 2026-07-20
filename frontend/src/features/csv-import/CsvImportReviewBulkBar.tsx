import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import {
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
  VestrySelectionMenuSeparator,
  vestrySelectionMenuShellClassName,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import {
  Cancel01Icon,
  CommandIcon,
  Copy01Icon,
  KeyframesMultipleAddIcon,
  Layers01Icon,
  MinusSignIcon,
  Tick02Icon,
  TickDouble02Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { LoaderCircle } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { listCsvImportAccountOptions, listCsvImportCategoryOptions } from './api'
import type { CsvImportAssignmentOption, CsvImportRowTransactionType } from './types'

const TRANSACTION_TYPE_OPTIONS: Array<{
  value: CsvImportRowTransactionType
  label: string
}> = [
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
  { value: 'transfer', label: 'Transfer' },
]

function viewMotion(reduceMotion: boolean) {
  return {
    initial: { opacity: 0 },
    animate: {
      opacity: 1,
      transition: {
        duration: reduceMotion ? 0.08 : 0.14,
        ease: [0.2, 0, 0, 1] as const,
      },
    },
    exit: {
      opacity: 0,
      transition: {
        duration: reduceMotion ? 0.08 : 0.1,
        ease: [0.4, 0, 1, 1] as const,
      },
    },
  }
}

export function CsvImportReviewBulkBar({
  selectedCount,
  busy,
  onClear,
  onAssignAccount,
  onAssignCategory,
  onAssignType,
  onInclude,
  onExclude,
  onNotDuplicate,
  onSkipDuplicates,
  requestedView,
  onRequestedViewHandled,
  proposedAccountOptions,
  proposedCategoryOptions,
  resolverStatus,
  resolvedCount = 0,
  onResolveWithAi,
  onAcceptAiFixes,
}: {
  selectedCount: number
  busy?: boolean
  onClear: () => void
  onAssignAccount: (option: CsvImportAssignmentOption) => void
  onAssignCategory: (option: CsvImportAssignmentOption) => void
  onAssignType: (transactionType: CsvImportRowTransactionType) => void
  onInclude: () => void
  onExclude: () => void
  /** Bulk duplicate decisions (re-imported overlapping statements). */
  onNotDuplicate?: () => void
  onSkipDuplicates?: () => void
  requestedView?: 'account' | 'category' | null
  onRequestedViewHandled?: () => void
  /** CSV-proposed entities (not yet in the ledger) offered alongside existing ones. */
  proposedAccountOptions?: CsvImportAssignmentOption[]
  proposedCategoryOptions?: CsvImportAssignmentOption[]
  resolverStatus?: 'queued' | 'working' | 'ready' | 'failed' | null
  resolvedCount?: number
  onResolveWithAi: () => void
  onAcceptAiFixes: () => void
}) {
  const [actionsOpen, setActionsOpen] = useState(false)
  const [view, setView] = useState<'actions' | 'account' | 'category' | 'type'>('actions')
  const [query, setQuery] = useState('')
  const [optionsLoading, setOptionsLoading] = useState(false)
  const [optionsError, setOptionsError] = useState<string | null>(null)
  const [accountOptions, setAccountOptions] = useState<CsvImportAssignmentOption[] | null>(null)
  const [categoryOptions, setCategoryOptions] = useState<CsvImportAssignmentOption[] | null>(null)
  const [dialogTop, setDialogTop] = useState<number | null>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const reduceMotion = Boolean(useReducedMotion())

  const runAction = (action: () => void) => {
    setActionsOpen(false)
    action()
  }

  const loadOptions = useCallback(() => {
    if (accountOptions !== null && categoryOptions !== null) return
    setOptionsLoading(true)
    setOptionsError(null)
    void Promise.all([listCsvImportAccountOptions(), listCsvImportCategoryOptions()])
      .then(([accounts, categories]) => {
        setAccountOptions(accounts)
        setCategoryOptions(categories)
      })
      .catch((error: unknown) => {
        setOptionsError(error instanceof Error ? error.message : 'Could not load options')
      })
      .finally(() => setOptionsLoading(false))
  }, [accountOptions, categoryOptions])

  const handleOpenChange = useCallback(
    (open: boolean) => {
      setActionsOpen(open)
      if (!open) {
        setView('actions')
        setQuery('')
        return
      }
      loadOptions()
    },
    [loadOptions]
  )

  const currentOptions = useMemo(() => {
    if (view === 'actions' || view === 'type') return []
    const existing = (view === 'account' ? accountOptions : categoryOptions) ?? []
    const proposed = (view === 'account' ? proposedAccountOptions : proposedCategoryOptions) ?? []
    const existingNames = new Set(
      existing.map((option) => `${option.path ?? option.name}`.toLocaleLowerCase())
    )
    return [
      ...existing,
      ...proposed.filter(
        (option) => !existingNames.has(`${option.path ?? option.name}`.toLocaleLowerCase())
      ),
    ]
  }, [view, accountOptions, categoryOptions, proposedAccountOptions, proposedCategoryOptions])
  const filteredOptions = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase()
    if (!normalizedQuery) return currentOptions
    return currentOptions.filter((option) =>
      `${option.name} ${option.path ?? ''}`.toLocaleLowerCase().includes(normalizedQuery)
    )
  }, [currentOptions, query])

  useEffect(() => {
    if (!requestedView || selectedCount === 0) return
    setView(requestedView)
    setQuery('')
    setActionsOpen(true)
    loadOptions()
    onRequestedViewHandled?.()
  }, [loadOptions, onRequestedViewHandled, requestedView, selectedCount])

  useEffect(() => {
    if (!actionsOpen) return
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') handleOpenChange(false)
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [actionsOpen, handleOpenChange])

  useLayoutEffect(() => {
    if (!actionsOpen) {
      setDialogTop(null)
      return
    }
    const dialog = dialogRef.current
    if (dialog && dialogTop === null) setDialogTop(dialog.getBoundingClientRect().top)
  }, [actionsOpen, dialogTop])

  if (selectedCount === 0) return null

  const selectOption = (
    option: CsvImportAssignmentOption,
    action: (value: CsvImportAssignmentOption) => void
  ) => {
    setActionsOpen(false)
    setView('actions')
    setQuery('')
    action(option)
  }

  return (
    <div
      className="absolute bottom-6 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1 rounded-full bg-white/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl"
      data-csv-selection-toolbar
    >
      <span className="mr-1 whitespace-nowrap text-[12px] font-medium text-zinc-700">
        {selectedCount} selected
      </span>

      <Button
        type="button"
        variant={resolverStatus === 'ready' && resolvedCount > 0 ? 'default' : 'outline'}
        size="sm"
        disabled={
          busy ||
          resolverStatus === 'queued' ||
          resolverStatus === 'working' ||
          (resolverStatus === 'ready' && resolvedCount === 0)
        }
        onClick={
          resolverStatus === 'ready' && resolvedCount > 0 ? onAcceptAiFixes : onResolveWithAi
        }
        className={cn(
          'h-7 rounded-full border-transparent px-2.5 text-[12px] shadow-[0px_0px_0px_1px_rgba(0,0,0,0.06),0px_1px_2px_-1px_rgba(0,0,0,0.06),0px_2px_4px_0px_rgba(0,0,0,0.04)] hover:shadow-[0px_0px_0px_1px_rgba(0,0,0,0.08),0px_1px_2px_-1px_rgba(0,0,0,0.08),0px_2px_4px_0px_rgba(0,0,0,0.06)]',
          resolverStatus === 'ready' && resolvedCount > 0
            ? 'bg-zinc-900 text-white hover:bg-zinc-800'
            : 'bg-white text-zinc-700'
        )}
      >
        {resolverStatus === 'queued' || resolverStatus === 'working' ? (
          <LoaderCircle className="size-3 animate-spin" aria-hidden />
        ) : (
          <HugeiconsIcon icon={KeyframesMultipleAddIcon} size={12} strokeWidth={1.6} aria-hidden />
        )}
        {resolverStatus === 'queued' || resolverStatus === 'working'
          ? 'Resolving…'
          : resolverStatus === 'ready' && resolvedCount > 0
            ? `Accept ${resolvedCount} fixes`
            : resolverStatus === 'ready'
              ? 'No safe fixes'
              : 'Intelligence Resolve'}
      </Button>

      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={busy}
        aria-label={busy ? 'Working…' : 'Actions'}
        onClick={() => handleOpenChange(true)}
        className="size-7 rounded-full border-[0.5px] border-black/[0.08] bg-white p-0 text-zinc-700 shadow-none"
      >
        <HugeiconsIcon icon={CommandIcon} size={12} strokeWidth={1.6} aria-hidden />
      </Button>

      {actionsOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              className={cn(
                'fixed inset-0 z-50 bg-black/20 p-4',
                dialogTop === null && 'flex items-center justify-center'
              )}
              onPointerDown={(event) => {
                if (event.target === event.currentTarget) handleOpenChange(false)
              }}
            >
              <dialog
                ref={dialogRef}
                open
                aria-modal="true"
                aria-label={
                  view === 'actions'
                    ? 'Bulk actions'
                    : `Select ${view === 'account' ? 'account' : view === 'category' ? 'category' : 'type'}`
                }
                className={cn(
                  'relative m-0 w-[calc(100%-2rem)] max-w-[420px] origin-top overflow-hidden border-0',
                  dialogTop !== null && 'absolute left-1/2 -translate-x-1/2',
                  vestrySelectionMenuShellClassName
                )}
                style={
                  dialogTop !== null ? { top: dialogTop, transformOrigin: 'top center' } : undefined
                }
                data-csv-actions-menu
              >
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div key={view} {...viewMotion(reduceMotion)}>
                    <div className="mb-0.5 flex h-6 items-center gap-1.5">
                      {view !== 'actions' ? (
                        <button
                          type="button"
                          onClick={() => {
                            setView('actions')
                            setQuery('')
                          }}
                          className="flex size-6 shrink-0 items-center justify-center rounded-lg text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                          aria-label="Back to actions"
                        >
                          <HugeiconsIcon
                            icon={ArrowLeft01Icon}
                            size={14}
                            strokeWidth={1.7}
                            aria-hidden
                          />
                        </button>
                      ) : null}
                      <span className="inline-flex h-6 items-center rounded-full bg-zinc-100 px-2 text-[11px] font-medium tabular-nums text-zinc-600">
                        {selectedCount.toLocaleString()} selected
                      </span>
                    </div>
                    <VestrySelectionMenuSearchInput
                      autoFocus
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder={
                        view === 'actions'
                          ? 'Type a command or search…'
                          : `Search ${
                              view === 'account'
                                ? 'accounts'
                                : view === 'category'
                                  ? 'categories'
                                  : 'types'
                            }…`
                      }
                      aria-label={
                        view === 'actions'
                          ? 'Search bulk actions'
                          : `Search ${
                              view === 'account'
                                ? 'accounts'
                                : view === 'category'
                                  ? 'categories'
                                  : 'types'
                            }`
                      }
                    />

                    <div className="-mx-3 max-h-[min(24rem,calc(100vh-12rem))] overflow-y-auto px-1 scrollbar-hide">
                      {view === 'actions' ? (
                        <>
                          <VestrySelectionMenuOption
                            className="mx-0 w-full"
                            icon={<HugeiconsIcon icon={Layers01Icon} size={14} strokeWidth={1.7} />}
                            label="Edit category…"
                            selected={false}
                            showCheck={false}
                            disabled={busy || optionsLoading}
                            onSelect={() => {
                              setView('category')
                              setQuery('')
                            }}
                          />
                          <VestrySelectionMenuOption
                            className="mx-0 w-full"
                            icon={
                              <HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />
                            }
                            label="Edit account…"
                            selected={false}
                            showCheck={false}
                            disabled={busy || optionsLoading}
                            onSelect={() => {
                              setView('account')
                              setQuery('')
                            }}
                          />
                          <VestrySelectionMenuOption
                            className="mx-0 w-full"
                            icon={<HugeiconsIcon icon={CommandIcon} size={14} strokeWidth={1.7} />}
                            label="Edit type…"
                            selected={false}
                            showCheck={false}
                            disabled={busy}
                            onSelect={() => {
                              setView('type')
                              setQuery('')
                            }}
                          />
                          <VestrySelectionMenuSeparator />
                          <VestrySelectionMenuOption
                            className="mx-0 w-full"
                            icon={<HugeiconsIcon icon={Tick02Icon} size={14} strokeWidth={1.7} />}
                            label="Include selected"
                            selected={false}
                            showCheck={false}
                            disabled={busy}
                            onSelect={() => runAction(onInclude)}
                          />
                          <VestrySelectionMenuOption
                            className="mx-0 w-full"
                            icon={
                              <HugeiconsIcon icon={MinusSignIcon} size={14} strokeWidth={1.7} />
                            }
                            label="Exclude selected"
                            selected={false}
                            showCheck={false}
                            disabled={busy}
                            onSelect={() => runAction(onExclude)}
                          />
                          {onNotDuplicate || onSkipDuplicates ? (
                            <VestrySelectionMenuSeparator />
                          ) : null}
                          {onNotDuplicate ? (
                            <VestrySelectionMenuOption
                              className="mx-0 w-full"
                              icon={
                                <HugeiconsIcon
                                  icon={TickDouble02Icon}
                                  size={14}
                                  strokeWidth={1.7}
                                />
                              }
                              label="Not duplicates — keep selected"
                              selected={false}
                              showCheck={false}
                              disabled={busy}
                              onSelect={() => runAction(onNotDuplicate)}
                            />
                          ) : null}
                          {onSkipDuplicates ? (
                            <VestrySelectionMenuOption
                              className="mx-0 w-full"
                              icon={<HugeiconsIcon icon={Copy01Icon} size={14} strokeWidth={1.7} />}
                              label="Skip selected as duplicates"
                              selected={false}
                              showCheck={false}
                              disabled={busy}
                              onSelect={() => runAction(onSkipDuplicates)}
                            />
                          ) : null}
                        </>
                      ) : view === 'type' ? (
                        TRANSACTION_TYPE_OPTIONS.filter((option) =>
                          option.label
                            .toLocaleLowerCase()
                            .includes(query.trim().toLocaleLowerCase())
                        ).map((option) => (
                          <VestrySelectionMenuOption
                            key={option.value}
                            className="mx-0 w-full"
                            label={option.label}
                            selected={false}
                            showCheck={false}
                            disabled={busy}
                            onSelect={() => {
                              setActionsOpen(false)
                              setView('actions')
                              setQuery('')
                              onAssignType(option.value)
                            }}
                          />
                        ))
                      ) : optionsLoading ? (
                        <p className="px-2 py-8 text-center text-[12px] text-zinc-400">Loading…</p>
                      ) : optionsError ? (
                        <p className="px-2 py-8 text-center text-[12px] text-zinc-500">
                          {optionsError}
                        </p>
                      ) : filteredOptions.length === 0 ? (
                        <div className="px-4 py-8 text-center">
                          <p className="text-[12px] text-zinc-500">
                            No existing {view === 'account' ? 'accounts' : 'categories'} found
                          </p>
                          <p className="mt-1 text-[11px] leading-4 text-zinc-400">
                            Add one in {view === 'account' ? 'Accounts' : 'Categories'}, then return
                            here.
                          </p>
                        </div>
                      ) : (
                        filteredOptions.map((option) => (
                          <VestrySelectionMenuOption
                            key={option.id}
                            className="mx-0 w-full"
                            icon={
                              <HugeiconsIcon
                                icon={view === 'account' ? WalletCardsIcon : Layers01Icon}
                                size={14}
                                strokeWidth={1.7}
                              />
                            }
                            label={option.name}
                            value={
                              option.proposal_key ? (
                                <span className="rounded-full border border-dashed border-zinc-300 px-1.5 py-px text-[10px] text-zinc-500">
                                  New
                                </span>
                              ) : option.path && option.path !== option.name ? (
                                option.path
                              ) : undefined
                            }
                            selected={false}
                            showCheck={false}
                            disabled={busy}
                            onSelect={() =>
                              selectOption(
                                option,
                                view === 'account' ? onAssignAccount : onAssignCategory
                              )
                            }
                          />
                        ))
                      )}
                    </div>
                  </motion.div>
                </AnimatePresence>
              </dialog>
            </div>,
            document.body
          )
        : null}

      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        disabled={busy}
        onClick={onClear}
        className="size-7 rounded-full text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
        aria-label="Clear selection"
      >
        <HugeiconsIcon icon={Cancel01Icon} size={13} strokeWidth={1.8} />
      </Button>
    </div>
  )
}
