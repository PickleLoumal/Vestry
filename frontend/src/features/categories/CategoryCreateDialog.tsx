import {
  CategoryTreeChildConnector,
  CategoryTreeTableGroupRail,
} from '@/components/common/CategoryTreeBranch'
import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog, DialogTitle } from '@/components/ui/dialog'
import {
  VestrySearchableSelection,
  VestrySelection,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { type FormEvent, useId, useRef, useState } from 'react'
import { CategoryIconPicker } from './CategoryIconPicker'
import { CategoryIconPreview } from './categoryIcons'
import { CategoryNameInput } from './CategoryNameInput'
import type { CategoryCreateInput, CategoryRecord, CategoryType } from './types'

export type CategoryCreateDraft = {
  mode: 'category' | 'subcategory'
  defaultType: CategoryType
  defaultParentId?: string | null
}

export function CategoryCreateDialog({
  draft,
  roots,
  onClose,
  onCreate,
}: {
  draft: CategoryCreateDraft
  roots: CategoryRecord[]
  onClose: () => void
  onCreate: (input: CategoryCreateInput) => Promise<void>
}) {
  const id = useId()
  const nameRef = useRef<HTMLInputElement>(null)
  const savingRef = useRef(false)
  const [name, setName] = useState('')
  const [color, setColor] = useState<string | null>(null)
  const [iconKey, setIconKey] = useState<string | null>(null)
  const [categoryType, setCategoryType] = useState<CategoryType>(draft.defaultType)
  const [parentId, setParentId] = useState(
    () => roots.find((root) => root.id === draft.defaultParentId)?.id ??
      roots.find((root) => root.type === draft.defaultType)?.id ?? roots[0]?.id ?? ''
  )
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isSubcategory = draft.mode === 'subcategory'
  const parent = roots.find((root) => root.id === parentId)
  const resolvedType = isSubcategory ? parent?.type : categoryType
  const canSubmit =
    name.trim().length > 0 &&
    (resolvedType === 'income' || resolvedType === 'expense') &&
    (!isSubcategory || Boolean(parent))

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (savingRef.current || !canSubmit) return
    if (resolvedType !== 'income' && resolvedType !== 'expense') return
    savingRef.current = true
    setSaving(true)
    setError(null)
    try {
      await onCreate({
        name: name.trim(),
        category_type: resolvedType,
        parent_id: isSubcategory ? parentId : null,
        icon_key: iconKey,
        ...(color ? { color } : {}),
      })
      onClose()
    } catch (cause) {
      setError(
        cause instanceof Error && cause.message.trim()
          ? cause.message
          : 'Could not create category. Try again.'
      )
    } finally {
      savingRef.current = false
      setSaving(false)
    }
  }

  const nameRow = (
    <div className={cn('relative flex h-11 min-w-0 items-center gap-2', isSubcategory && 'pl-[26px]')}>
      {isSubcategory ? (
        <CategoryTreeChildConnector
          isLast
          showEndMask={false}
          connectorClassName="left-[7.5px] top-1/2 h-3 w-2 -translate-y-full rounded-bl-[8px]"
        />
      ) : null}
      <CategoryIconPicker
        value={iconKey}
        name={name}
        disabled={saving}
        onChange={setIconKey}
        color={color}
        onColorChange={setColor}
      />
      <CategoryNameInput
        ref={nameRef}
        id={`${id}-name`}
        aria-label="Name"
        placeholder={isSubcategory ? 'Subcategory name' : 'Category name'}
        value={name}
        onChange={(event) => {
          setName(event.target.value)
          setError(null)
        }}
        disabled={saving}
        required
        autoComplete="off"
        aria-describedby={error ? `${id}-error` : undefined}
      />
      {!isSubcategory ? (
        <VestrySelection
          ariaLabel="Type"
          options={[
            { value: 'expense', label: 'Expense' },
            { value: 'income', label: 'Income' },
          ]}
          value={categoryType}
          onValueChange={(value) => {
            if (value === 'income' || value === 'expense') setCategoryType(value)
            setError(null)
          }}
          disabled={saving}
          triggerClassName="h-7 w-[100px] shrink-0 border-0 bg-transparent px-2 text-muted-foreground hover:bg-muted"
        />
      ) : null}
    </div>
  )

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !savingRef.current) onClose()
      }}
    >
      <VestryLightDialogContent
        aria-describedby={undefined}
        showClose={false}
        className="w-[min(92vw,400px)] max-h-[calc(100dvh-2rem)] overflow-y-auto p-5 supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px]"
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          nameRef.current?.focus()
        }}
        onEscapeKeyDown={(event) => {
          if (savingRef.current) event.preventDefault()
        }}
        onPointerDownOutside={(event) => {
          if (savingRef.current) event.preventDefault()
        }}
      >
        <form onSubmit={(event) => void submit(event)} className="space-y-4" aria-busy={saving}>
          <DialogTitle className="text-[14px] font-medium tracking-[-0.02em] text-foreground">
            {isSubcategory ? 'New subcategory' : 'New category'}
          </DialogTitle>
          {isSubcategory ? (
            <CategoryTreeTableGroupRail gridClassName="grid-cols-1" showRail>
              <div className="relative z-[2] flex h-11 min-w-0 items-center gap-2">
                <span className="mr-1.5 flex size-4 shrink-0 items-center justify-center">
                  <CategoryIconPreview iconKey={parent?.icon_key} name={parent?.name ?? ''} color={parent?.color} />
                </span>
                <VestrySearchableSelection
                  ariaLabel="Category"
                  options={roots.map((root) => ({ value: root.id, label: root.name, icon: <CategoryIconPreview iconKey={root.icon_key} name={root.name} color={root.color} size={20} /> }))}
                  value={parent?.id}
                  onValueChange={(value) => {
                    setParentId(value)
                    setError(null)
                  }}
                  placeholder="Select category"
                  searchPlaceholder="Search categories"
                  disabled={saving}
                  triggerClassName="-ml-1.5 h-7 min-w-0 flex-1 rounded-md border-0 bg-transparent px-1.5 font-medium hover:bg-muted"
                />
              </div>
              {nameRow}
            </CategoryTreeTableGroupRail>
          ) : nameRow}
          {error ? (
            <p id={`${id}-error`} role="alert" className="text-[12px] text-red-ink">{error}</p>
          ) : null}
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="ghost" disabled={saving} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!canSubmit || saving}>
              Create
            </Button>
          </div>
        </form>
      </VestryLightDialogContent>
    </Dialog>
  )
}
