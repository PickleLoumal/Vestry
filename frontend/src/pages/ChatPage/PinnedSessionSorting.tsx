import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { cn } from '@/lib/utils'
import { createContext, useContext, useState, type ReactNode } from 'react'

type DropPosition = 'before' | 'after'
const SortingContext = createContext<{
  ids: string[]
  draggedId: string | null
  landing: { id: string; position: DropPosition } | null
  start: (id: string) => void
  hover: (id: string, position: DropPosition) => void
  move: (active: string, over: string, position?: DropPosition) => void
  finish: () => void
}>(null!)

/** DraggableSessionList.tsx: native drag, row midpoint, source-row feedback. */
export function PinnedSessionSorting({
  ids,
  onMove,
  onStart,
  onFinish,
  children,
}: {
  ids: string[]
  onMove: (active: string, over: string, position?: DropPosition) => void
  onStart: () => void
  onFinish: () => void
  children: ReactNode
}) {
  const [draggedId, setDraggedId] = useState<string | null>(null)
  const [landing, setLanding] = useState<{
    id: string
    position: DropPosition
  } | null>(null)
  return (
    <SortingContext.Provider
      value={{
        ids,
        draggedId,
        landing,
        start: (id) => {
          setDraggedId(id)
          onStart()
        },
        hover: (id, position) => setLanding({ id, position }),
        move: onMove,
        finish: () => {
          setDraggedId(null)
          setLanding(null)
          onFinish()
        },
      }}
    >
      {children}
    </SortingContext.Provider>
  )
}

export function SortablePinnedSession({
  id,
  label,
  disabled,
  children,
}: { id: string; label: string; disabled: boolean; children: ReactNode }) {
  const reduce = usePrefersReducedMotion()
  const sorting = useContext(SortingContext)
  const isDragging = sorting.draggedId === id
  const landing = sorting.landing?.id === id ? sorting.landing.position : null
  return (
    <div className="group/pinned relative" data-pinned-session={id}>
      <fieldset
        tabIndex={disabled ? -1 : 0}
        aria-label={`Reorder ${label}`}
        draggable={!disabled}
        className={cn('relative m-0 min-w-0 rounded-lg p-0', isDragging ? 'border border-dashed border-[var(--primary)]' : 'border-0')}
        style={{
          transform: isDragging && !reduce ? 'scale(0.98)' : undefined,
          transition: reduce ? undefined : 'all 150ms',
          opacity: isDragging ? 0.4 : 1,
        }}
        onDragStart={(event) => {
          sorting.start(id)
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('text/plain', id)
        }}
        onDragOver={(event) => {
          if (!sorting.draggedId || disabled) return
          event.preventDefault()
          event.dataTransfer.dropEffect = 'move'
          const rect = event.currentTarget.getBoundingClientRect()
          sorting.hover(id, event.clientY < rect.top + rect.height / 2 ? 'before' : 'after')
        }}
        onDrop={(event) => {
          if (!sorting.draggedId || disabled) return
          event.preventDefault()
          sorting.move(sorting.draggedId, id, landing ?? 'before')
          sorting.finish()
        }}
        onDragEnd={sorting.finish}
        onKeyDown={(event) => {
          if (disabled || !event.altKey || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown'))
            return
          event.preventDefault()
          const index = sorting.ids.indexOf(id)
          const target = index + (event.key === 'ArrowUp' ? -1 : 1)
          if (target < 0 || target >= sorting.ids.length) return
          sorting.move(id, sorting.ids[target])
        }}
      >
        {children}
      </fieldset>
      {landing ? (
        <span
          aria-hidden
          data-pinned-drop-position={landing}
          className={cn(
            'pointer-events-none absolute inset-x-0 z-30 h-0.5 rounded bg-foreground/60',
            landing === 'after' ? '-bottom-0.5' : '-top-0.5'
          )}
        />
      ) : null}
    </div>
  )
}
