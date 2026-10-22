import {
  CategoryTreeChildConnector,
  CategoryTreeTableGroupRail,
} from '@/components/common/CategoryTreeBranch'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'
import { MetaStaticPill } from './metaPills'

export type CategoryPathPreviewModel = {
  name: string
  iconKey?: string | null
  parentIconKey?: string | null
  /** Hierarchy segments; last segment is the selected category. */
  path?: string[] | null
}

/** Shared compact parent/leaf geometry for detail-sidebar hierarchies. */
export function DetailTreePreview({
  parent,
  leaves,
  className,
}: {
  parent: ReactNode
  leaves: { id: string; content: ReactNode }[]
  className?: string
}) {
  return (
    <div className={cn('px-1', className)}>
      <CategoryTreeTableGroupRail
        gridClassName="grid-cols-1"
        showRail={leaves.length > 1}
        railClassName="top-[26px] bottom-[26px]"
      >
        <div className="flex min-h-7 items-center gap-2 text-[13px] text-strong">{parent}</div>
        {leaves.map((leaf, index) => (
          <div
            key={leaf.id}
            className="relative mt-0.5 flex min-h-7 items-center gap-2 pl-[26px] text-[13px] text-strong"
          >
            <CategoryTreeChildConnector
              isLast={index === leaves.length - 1}
              showEndMask={false}
              connectorClassName="left-[7.5px] top-1/2 h-3 w-2 -translate-y-full rounded-bl-[8px]"
            />
            {leaf.content}
          </div>
        ))}
      </CategoryTreeTableGroupRail>
    </div>
  )
}

/** Selected category path used in review detail sidebars. */
export function CategoryPathPreview({
  category,
  leafSlot,
  parentSlot,
  parentTestId = 'category-parent-pill',
  className,
}: {
  category: CategoryPathPreviewModel
  /** Replaces the selected node (e.g. a solid editable category pill). */
  leafSlot?: ReactNode
  /** Replaces the parent pill while keeping its hierarchy position. */
  parentSlot?: ReactNode
  parentTestId?: string
  className?: string
}) {
  const path = category.path?.length ? category.path : [category.name]
  const selected = path.at(-1) || category.name
  const parents = path.slice(0, -1)
  const parent = parents.length ? parents.join(' / ') : null

  const selectedRow = leafSlot ?? (
    <>
      <span className="flex size-4 shrink-0 items-center justify-center">
        <CategoryIconPreview iconKey={category.iconKey} name={selected} size={20} />
      </span>
      <span className="min-w-0 truncate font-medium text-foreground">{selected}</span>
    </>
  )

  if (!parent && !parentSlot) {
    return (
      <div className={cn('flex min-h-7 items-center gap-2 px-1 text-[13px] text-strong', className)}>
        {selectedRow}
      </div>
    )
  }

  return (
    <DetailTreePreview
      className={className}
      parent={
        parentSlot ?? (
          <MetaStaticPill
            testId={parentTestId}
            label={parent ?? ''}
            leading={
              <span className="flex size-4 shrink-0 items-center justify-center">
                <CategoryIconPreview iconKey={category.parentIconKey} name={parent ?? ''} size={20} />
              </span>
            }
          />
        )
      }
      leaves={[{ id: 'selected', content: selectedRow }]}
    />
  )
}
