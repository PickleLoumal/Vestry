import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import {
  Cancel01Icon,
  CommandIcon,
  Copy01Icon,
  KeyframesMultipleAddIcon,
  Layers01Icon,
  MinusSignIcon,
  Search01Icon,
  Tick02Icon,
  TickDouble02Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { LoaderCircle } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { listCsvImportAccountOptions, listCsvImportCategoryOptions } from './api'
import type { CsvImportAssignmentOption } from './types'

export function CsvImportReviewBulkBar({
  selectedCount,
  busy,
  onClear,
  onAssignAccount,
  onAssignCategory,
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
  const [view, setView] = useState<'actions' | 'account' | 'category'>('actions')
  const [query, setQuery] = useState('')
  const [optionsLoading, setOptionsLoading] = useState(false)
  const [optionsError, setOptionsError] = useState<string | null>(null)
  const [accountOptions, setAccountOptions] = useState<CsvImportAssignmentOption[] | null>(null)
  const [categoryOptions, setCategoryOptions] = useState<CsvImportAssignmentOption[] | null>(null)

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

  const handleOpenChange = (open: boolean) => {
    setActionsOpen(open)
    if (!open) {
      setView('actions')
      setQuery('')
      return
    }
    loadOptions()
  }

  const currentOptions = useMemo(() => {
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
          <HugeiconsIcon
            icon={KeyframesMultipleAddIcon}
            size={12}
            strokeWidth={1.6}
            aria-hidden
          />
        )}
        {resolverStatus === 'queued' || resolverStatus === 'working'
          ? 'Resolving…'
          : resolverStatus === 'ready' && resolvedCount > 0
            ? `Accept ${resolvedCount} fixes`
            : resolverStatus === 'ready'
              ? 'No safe fixes'
              : 'Intelligence Resolve'}
      </Button>

      <Popover open={actionsOpen} onOpenChange={handleOpenChange}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            aria-label={busy ? 'Working…' : 'Actions'}
            className="size-7 rounded-full border-[0.5px] border-black/[0.08] bg-white p-0 text-zinc-700 shadow-none"
          >
            <HugeiconsIcon icon={CommandIcon} size={12} strokeWidth={1.6} aria-hidden />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          side="top"
          align="center"
          sideOffset={10}
          className="w-[380px] rounded-2xl border-black/[0.08] bg-white p-2 shadow-[0_18px_54px_-18px_rgba(0,0,0,0.35)]"
          data-csv-actions-menu
        >
          <div className="flex items-center gap-2 px-2 pb-2 pt-1">
            {view !== 'actions' ? (
              <button
                type="button"
                onClick={() => {
                  setView('actions')
                  setQuery('')
                }}
                className="-ml-1 flex size-7 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                aria-label="Back to actions"
              >
                <HugeiconsIcon icon={ArrowLeft01Icon} size={14} strokeWidth={1.7} aria-hidden />
              </button>
            ) : null}
            <span className="rounded-md bg-zinc-100 px-2 py-1 text-[11px] font-medium text-zinc-600">
              {selectedCount} selected
            </span>
          </div>
          <label className="flex h-10 items-center gap-2 border-b border-zinc-100 px-2 text-zinc-400">
            <HugeiconsIcon icon={Search01Icon} size={14} strokeWidth={1.6} aria-hidden />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={
                view === 'actions'
                  ? 'Type a command or search…'
                  : `Search ${view === 'account' ? 'accounts' : 'categories'}…`
              }
              className="h-full min-w-0 flex-1 border-0 bg-transparent p-0 text-[13px] text-zinc-800 outline-none placeholder:text-zinc-400 focus:ring-0"
            />
          </label>

          <div className="max-h-72 overflow-y-auto pt-1">
            {view === 'actions' ? (
              <>
                <ActionMenuItem
                  icon={Layers01Icon}
                  label="Edit category…"
                  disabled={busy || optionsLoading}
                  onClick={() => {
                    setView('category')
                    setQuery('')
                  }}
                />
                <ActionMenuItem
                  icon={WalletCardsIcon}
                  label="Edit account…"
                  disabled={busy || optionsLoading}
                  onClick={() => {
                    setView('account')
                    setQuery('')
                  }}
                />
                <div className="my-1 border-t border-zinc-100" />
                <ActionMenuItem
                  icon={Tick02Icon}
                  label="Include selected"
                  disabled={busy}
                  onClick={() => runAction(onInclude)}
                />
                <ActionMenuItem
                  icon={MinusSignIcon}
                  label="Exclude selected"
                  disabled={busy}
                  onClick={() => runAction(onExclude)}
                />
                {onNotDuplicate || onSkipDuplicates ? (
                  <div className="my-1 border-t border-zinc-100" />
                ) : null}
                {onNotDuplicate ? (
                  <ActionMenuItem
                    icon={TickDouble02Icon}
                    label="Not duplicates — keep selected"
                    disabled={busy}
                    onClick={() => runAction(onNotDuplicate)}
                  />
                ) : null}
                {onSkipDuplicates ? (
                  <ActionMenuItem
                    icon={Copy01Icon}
                    label="Skip selected as duplicates"
                    disabled={busy}
                    onClick={() => runAction(onSkipDuplicates)}
                  />
                ) : null}
              </>
            ) : optionsLoading ? (
              <p className="px-2 py-8 text-center text-[12px] text-zinc-400">Loading…</p>
            ) : optionsError ? (
              <p className="px-2 py-8 text-center text-[12px] text-zinc-500">{optionsError}</p>
            ) : filteredOptions.length === 0 ? (
              <div className="px-4 py-8 text-center">
                <p className="text-[12px] text-zinc-500">
                  No existing {view === 'account' ? 'accounts' : 'categories'} found
                </p>
                <p className="mt-1 text-[11px] leading-4 text-zinc-400">
                  Add one in {view === 'account' ? 'Accounts' : 'Categories'}, then return here.
                </p>
              </div>
            ) : (
              filteredOptions.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    selectOption(option, view === 'account' ? onAssignAccount : onAssignCategory)
                  }
                  className="flex min-h-10 w-full items-center gap-2 rounded-[10px] px-2 py-2 text-left transition-colors hover:bg-zinc-50 disabled:opacity-50"
                >
                  <HugeiconsIcon
                    icon={view === 'account' ? WalletCardsIcon : Layers01Icon}
                    size={14}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12px] text-zinc-700">{option.name}</span>
                    {option.path && option.path !== option.name ? (
                      <span className="block truncate text-[10px] text-zinc-400">
                        {option.path}
                      </span>
                    ) : null}
                  </span>
                  {option.proposal_key ? (
                    <span className="shrink-0 rounded-full border border-dashed border-zinc-300 px-1.5 py-px text-[10px] text-zinc-500">
                      New
                    </span>
                  ) : null}
                </button>
              ))
            )}
          </div>
        </PopoverContent>
      </Popover>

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

function ActionMenuItem({
  icon,
  label,
  disabled,
  onClick,
}: {
  icon: IconSvgElement
  label: string
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="flex h-10 w-full items-center gap-2 rounded-[10px] px-2 text-left text-[12px] text-zinc-700 transition-colors hover:bg-zinc-50 disabled:opacity-50"
    >
      <HugeiconsIcon
        icon={icon}
        size={14}
        strokeWidth={1.7}
        className="text-zinc-400"
        aria-hidden
      />
      {label}
    </button>
  )
}
