import { cn } from '@/lib/utils'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { MouseEvent, PointerEvent as ReactPointerEvent } from 'react'

type DragState = {
  pointerId: number
  didMove: boolean
  startPosition: number
  startSize: number
}

type AppSidebarResizeHandleProps = {
  defaultSize: number
  edge?: 'left' | 'right'
  ariaLabel?: string
  minimumSize?: number
  maximumSize?: number
  disabled?: boolean
  getCurrentSize: () => number
  onResizeEnd?: (size: number) => void
  onResizingChange?: (resizing: boolean) => void
  setSize: (size: number) => void
}

/**
 * Source-faithful adaptation of Codex's right-edge resize primitive.
 *
 * The host shell already begins at the window top, so its hit target uses
 * `inset-y-0` instead of Codex's `-top-toolbar ... bottom-0` boundary offset.
 */
export function AppSidebarResizeHandle({
  defaultSize,
  edge = 'right',
  ariaLabel,
  minimumSize,
  maximumSize,
  disabled = false,
  getCurrentSize,
  onResizeEnd,
  onResizingChange,
  setSize,
}: AppSidebarResizeHandleProps) {
  const [isResizing, setIsResizing] = useState(false)
  const dragStateRef = useRef<DragState | null>(null)
  const direction = edge === 'left' ? -1 : 1
  const keyboardResizable =
    ariaLabel !== undefined && minimumSize !== undefined && maximumSize !== undefined

  useEffect(() => {
    if (!isResizing) return

    const handlePointerMove = (event: globalThis.PointerEvent) => {
      event.preventDefault()
      const drag = dragStateRef.current
      if (!drag || event.pointerId !== drag.pointerId) return
      if (!drag.didMove && Math.abs(event.clientX - drag.startPosition) < 4) return
      drag.didMove = true
      setSize(drag.startSize + direction * (event.clientX - drag.startPosition))
    }

    const finishResize = (event: globalThis.PointerEvent) => {
      event.preventDefault()
      const drag = dragStateRef.current
      if (!drag || event.pointerId !== drag.pointerId) return
      if (drag?.didMove) {
        const size = drag.startSize + direction * (event.clientX - drag.startPosition)
        setSize(size)
        onResizeEnd?.(size)
      }
      dragStateRef.current = null
      setIsResizing(false)
      onResizingChange?.(false)
    }

    const cancelResize = () => {
      const drag = dragStateRef.current
      if (!drag) return
      if (drag.didMove) setSize(drag.startSize)
      dragStateRef.current = null
      setIsResizing(false)
      onResizingChange?.(false)
    }
    const handlePointerCancel = (event: globalThis.PointerEvent) => {
      if (event.pointerId === dragStateRef.current?.pointerId) cancelResize()
    }
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !dragStateRef.current) return
      event.preventDefault()
      event.stopImmediatePropagation()
      cancelResize()
    }

    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', finishResize)
    window.addEventListener('pointercancel', handlePointerCancel)
    window.addEventListener('keydown', handleEscape, true)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', finishResize)
      window.removeEventListener('pointercancel', handlePointerCancel)
      window.removeEventListener('keydown', handleEscape, true)
    }
  }, [direction, isResizing, onResizeEnd, onResizingChange, setSize])

  const handlePointerDown = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (disabled || event.button !== 0) return
      event.preventDefault()
      event.currentTarget.setPointerCapture?.(event.pointerId)
      dragStateRef.current = {
        pointerId: event.pointerId,
        didMove: false,
        startPosition: event.clientX,
        startSize: getCurrentSize(),
      }
      setIsResizing(true)
      onResizingChange?.(true)
    },
    [disabled, getCurrentSize, onResizingChange]
  )

  const handleClick = useCallback(
    (event: MouseEvent<HTMLDivElement>) => {
      if (disabled || event.detail !== 2) return
      event.preventDefault()
      dragStateRef.current = null
      setIsResizing(false)
      onResizingChange?.(false)
      const size = Math.min(
        maximumSize ?? Infinity,
        Math.max(minimumSize ?? -Infinity, defaultSize)
      )
      setSize(size)
      onResizeEnd?.(size)
    },
    [defaultSize, disabled, maximumSize, minimumSize, onResizeEnd, onResizingChange, setSize]
  )

  return (
    // biome-ignore lint/a11y/useFocusableInteractive: Codex's left-sidebar instance intentionally omits keyboard-resize props and tabIndex.
    // biome-ignore lint/a11y/useKeyWithClickEvents: Source reset behavior is a pointer double-click (`click.detail === 2`).
    // biome-ignore lint/a11y/useSemanticElements: The recovered primitive is a div separator with a nested visual line, not an hr.
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      aria-valuemin={minimumSize}
      aria-valuemax={maximumSize}
      aria-valuenow={keyboardResizable ? getCurrentSize() : undefined}
      tabIndex={keyboardResizable ? 0 : undefined}
      className={cn(
        'electron-no-drag group absolute inset-y-0 w-4 touch-none select-none outline-none',
        edge === 'left'
          ? 'left-0 z-40 flex -translate-x-2'
          : 'right-0 z-20 hidden translate-x-2 md:flex',
        keyboardResizable &&
          'focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-subtle',
        'cursor-col-resize active:cursor-col-resize',
        disabled && 'pointer-events-none opacity-0'
      )}
      onClick={handleClick}
      onPointerDown={handlePointerDown}
      onKeyDown={
        keyboardResizable
          ? (event) => {
              const delta =
                event.key === 'ArrowRight'
                  ? direction * 10
                  : event.key === 'ArrowLeft'
                    ? direction * -10
                    : null
              const target =
                event.key === 'Home'
                  ? minimumSize
                  : event.key === 'End'
                    ? maximumSize
                    : delta === null
                      ? undefined
                      : getCurrentSize() + delta
              if (target === undefined) return
              event.preventDefault()
              event.stopPropagation()
              const size = Math.min(maximumSize!, Math.max(minimumSize!, target))
              setSize(size)
              onResizeEnd?.(size)
            }
          : undefined
      }
    >
      <div
        className={cn(
          'sidebar-resize-handle-line pointer-events-none m-auto h-full w-px bg-gradient-to-b from-transparent via-zinc-500/25 to-transparent opacity-0',
          'group-hover:opacity-100 group-active:opacity-100',
          isResizing && 'opacity-100'
        )}
      />
    </div>
  )
}
