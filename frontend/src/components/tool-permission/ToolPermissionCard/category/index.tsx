import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { CategoryPathPreview } from '@/components/transactions/review-detail/CategoryPathPreview'
import { META_PILL_EMPTY, MetaFilledPill } from '@/components/transactions/review-detail/metaPills'
import { Button } from '@/components/ui/Button'
import { Badge, badgeVariants } from '@/components/ui/badge'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { CategoryNameInput } from '@/features/categories/CategoryNameInput'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { Cancel01Icon, Delete02Icon, Edit02Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import type { ProposalItemView } from '../../proposals/types'
import type { ProposalLedgerDraftCtx } from '../shared/controls'
import { editableFieldsForItem } from '../shared/fieldConfig'
import { asRecord } from '../shared/formatters'
import { proposalStatusBadgeVariant, proposalStatusLabel } from '../shared/statusLabels'
import type { DraftValue } from '../shared/types'

type Props = {
  item: ProposalItemView
  status: string
  editing: boolean
  canEdit: boolean
  saving: boolean
  values: Record<string, DraftValue>
  ledger: ProposalLedgerDraftCtx
  setValue: (key: string, value: DraftValue) => void
  onEdit: () => void
  onCancel: () => void
  onSave: () => void
}

export function CategoryProposal({
  item,
  status,
  editing,
  canEdit,
  saving,
  values,
  ledger,
  setValue,
  onEdit,
  onCancel,
  onSave,
}: Props) {
  const [parentOpen, setParentOpen] = useState(false)
  const details = item.current_revision.details
  const change = asRecord(item.current_revision.payload.change)
  const before = asRecord(details.before)
  const after = asRecord(details.after)
  const affected = Array.isArray(details.affected_categories) ? details.affected_categories : []
  const deleting = change.action === 'delete'
  const category = deleting ? before : after
  const changedPath = change.action === 'update' && before.full_path !== after.full_path
  const renderPath = (record: Record<string, unknown>, editable = false) => {
    const originalName = String(record.name ?? '')
    const name = editable ? String(values.name ?? originalName) : originalName
    const fullPath = String(record.full_path ?? originalName)
    const originalParent =
      record.parent_id && fullPath.endsWith(` / ${originalName}`)
        ? fullPath.slice(0, -` / ${originalName}`.length)
        : null
    const parentId = editable ? String(values.parent_id ?? '') : String(record.parent_id ?? '')
    const parent = parentId
      ? (ledger.categoryOptions.find((option) => option.id === parentId)?.name ?? originalParent)
      : null
    const parentPicker =
      editable && record.parent_id ? (
        <Popover open={parentOpen} onOpenChange={setParentOpen}>
          <PopoverTrigger asChild>
            <MetaFilledPill
              label={parent || 'No parent'}
              aria-label="Parent category"
              disabled={saving}
              className={META_PILL_EMPTY}
              leading={
                parent ? (
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    <CategoryTreeMarker color={defaultColorForName(parent)} group />
                  </span>
                ) : undefined
              }
            />
          </PopoverTrigger>
          <VestrySelectionMenuContent align="start" className="min-w-48">
            <VestrySelectionMenuOption
              label="No parent"
              selected={!parentId}
              onSelect={() => {
                setValue('parent_id', '')
                setParentOpen(false)
              }}
            />
            {ledger.categoryOptions
              .filter((option) => !option.parent_id && option.id !== change.category_id)
              .map((option) => (
                <VestrySelectionMenuOption
                  key={option.id}
                  label={option.name}
                  selected={parentId === option.id}
                  onSelect={() => {
                    setValue('parent_id', option.id)
                    setParentOpen(false)
                  }}
                />
              ))}
          </VestrySelectionMenuContent>
        </Popover>
      ) : undefined
    return (
      <CategoryPathPreview
        category={{ name, path: parent ? [parent, name] : [name] }}
        parentSlot={parentPicker}
        leafSlot={
          <>
            {change.action === 'create' ? (
              <Badge
                variant="warning"
                size="sm"
                className="shrink-0 rounded-md border-0 bg-amber-soft text-amber-ink hover:bg-amber-soft"
              >
                New
              </Badge>
            ) : null}
            <span className="flex size-4 shrink-0 items-center justify-center">
              <CategoryTreeMarker
                color={String(record.color || defaultColorForName(originalName))}
                group={!parentId}
              />
            </span>
            {editable ? (
              <CategoryNameInput
                aria-label="Name"
                value={name}
                disabled={saving}
                className="w-40 max-w-full"
                autoFocus
                onChange={(event) => setValue('name', event.target.value)}
                onKeyDown={(event) => {
                  if (event.nativeEvent.isComposing) return
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    onSave()
                  }
                  if (event.key === 'Escape') {
                    event.preventDefault()
                    onCancel()
                  }
                }}
              />
            ) : (
              <span className="min-w-0 truncate font-medium text-foreground">{name}</span>
            )}
          </>
        }
      />
    )
  }
  return (
    <div className="space-y-3">
      <div className="flex items-start gap-3">
        {change.action !== 'create' ? (
          <HugeiconsIcon
            icon={deleting ? Delete02Icon : Edit02Icon}
            size={16}
            className="mt-1.5 shrink-0 text-subtle"
            role="img"
            aria-label={deleting ? 'Remove category' : 'Update category'}
          />
        ) : null}
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-3">
          {changedPath ? (
            <>
              <div aria-label="Previous category" className="opacity-50">
                {renderPath(before)}
              </div>
              <HugeiconsIcon
                icon={ArrowRight01Icon}
                size={14}
                className="text-subtle"
                aria-hidden
              />
            </>
          ) : null}
          <div aria-label={deleting ? 'Category to remove' : 'Proposed category'}>
            {renderPath(category, editing)}
          </div>
          {change.action === 'update' && before.type !== after.type ? (
            <span className="text-xs text-muted-foreground">
              {String(before.type)} → {String(after.type)}
            </span>
          ) : null}
        </div>
        {status !== 'pending' ? (
          <output
            className={badgeVariants({
              variant: proposalStatusBadgeVariant(status),
              size: 'sm',
              className: 'ml-auto mt-1 shrink-0',
            })}
            aria-label={proposalStatusLabel(status)}
          >
            {proposalStatusLabel(status)}
          </output>
        ) : editing ? (
          <div className="ml-auto flex shrink-0 gap-1">
            <Button
              size="icon-sm"
              aria-label="Save changes"
              title="Save changes"
              onClick={onSave}
              disabled={saving}
            >
              <HugeiconsIcon icon={Tick02Icon} size={16} aria-hidden />
            </Button>
            <Button
              size="icon-sm"
              variant="ghost"
              aria-label="Cancel edit"
              title="Cancel edit"
              onClick={onCancel}
              disabled={saving}
            >
              <HugeiconsIcon icon={Cancel01Icon} size={16} aria-hidden />
            </Button>
          </div>
        ) : canEdit && editableFieldsForItem(item).length > 0 ? (
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label="Edit category"
            title="Edit category"
            onClick={onEdit}
          >
            <HugeiconsIcon icon={Edit02Icon} size={16} aria-hidden />
          </Button>
        ) : null}
      </div>
      {affected.length > 0 ? (
        <p className="text-xs text-muted-foreground">
          Clear category budgets from {String(details.budget_reset_from)}:{' '}
          {affected.map(String).join(', ')}.
        </p>
      ) : null}
    </div>
  )
}
