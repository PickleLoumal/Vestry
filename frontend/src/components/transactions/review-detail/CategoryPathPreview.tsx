import {
  CategoryTreeChildConnector,
  CategoryTreeMarker,
} from '@/components/common/CategoryTreeBranch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import type { ReactNode } from 'react'
import { MetaStaticPill } from './metaPills'

export type CategoryPathPreviewModel = {
  name: string
  /** Hierarchy segments; last segment is the selected category. */
  path?: string[] | null
}

/** Selected category path used in review detail sidebars. */
export function CategoryPathPreview({
  category,
  leafSlot,
  parentSlot,
  parentTestId = 'category-parent-pill',
}: {
  category: CategoryPathPreviewModel
  /** Replaces the selected node (e.g. a solid editable category pill). */
  leafSlot?: ReactNode
  /** Replaces the parent pill while keeping its hierarchy position. */
  parentSlot?: ReactNode
  parentTestId?: string
}) {
  const path = category.path?.length ? category.path : [category.name]
  const selected = path.at(-1) || category.name
  const parents = path.slice(0, -1)
  const parent = parents.length ? parents.join(' / ') : null

  const selectedRow = leafSlot ?? (
    <>
      <span className="flex size-4 shrink-0 items-center justify-center">
        <CategoryTreeMarker color={defaultColorForName(selected)} />
      </span>
      <span className="min-w-0 truncate font-medium text-zinc-900">{selected}</span>
    </>
  )

  if (!parent && !parentSlot) {
    return (
      <div className="flex min-h-7 items-center gap-2 px-1 text-[13px] text-zinc-700">
        {selectedRow}
      </div>
    )
  }

  return (
    <div className="px-1">
      <div className="flex min-h-7 items-center gap-2 text-[13px] text-zinc-700">
        {parentSlot ?? (
          <MetaStaticPill
            testId={parentTestId}
            label={parent ?? ''}
            leading={
              <span className="flex size-4 shrink-0 items-center justify-center">
                <CategoryTreeMarker color={defaultColorForName(parent ?? '')} group />
              </span>
            }
          />
        )}
      </div>
      <div className="relative mt-0.5 flex min-h-7 items-center gap-2 pl-[26px] text-[13px] text-zinc-700">
        <CategoryTreeChildConnector
          isLast
          showEndMask={false}
          connectorClassName="left-[7.5px] top-1/2 h-3 w-2 -translate-y-full rounded-bl-[8px]"
        />
        {selectedRow}
      </div>
    </div>
  )
}
