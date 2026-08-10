import { cn } from '@/lib/utils'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { MouseEvent, PointerEvent as ReactPointerEvent } from 'react'

type DragState = {
  didMove: boolean
  startPosition: number
  startSize: number
}

type AppSidebarResizeHandleProps = {
  defaultSize: number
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
  disabled = false,
  getCurrentSize,
  onResizeEnd,
  onResizingChange,
  setSize,
}: AppSidebarResizeHandleProps) {
  const [isResizing, setIsResizing] = useState(false)
  const dragStateRef = useRef<DragState | null>(null)

  useEffect(() => {
    if (!isResizing) return

    const handlePointerMove = (event: globalThis.PointerEvent) => {
      event.preventDefault()
      const drag = dragStateRef.current
      if (!drag) return
      if (event.clientX !== drag.startPosition) drag.didMove = true
      setSize(drag.startSize + event.clientX - drag.startPosition)
    }

    const finishResize = (event: globalThis.PointerEvent) => {
      event.preventDefault()
      const drag = dragStateRef.current
      if (drag?.didMove) {
        const size = drag.startSize + event.clientX - drag.startPosition
        setSize(size)
        onResizeEnd?.(size)
      }
      dragStateRef.current = null
      setIsResizing(false)
      onResizingChange?.(false)
    }

    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', finishResize)
    window.addEventListener('pointercancel', finishResize)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', finishResize)
      window.removeEventListener('pointercancel', finishResize)
    }
  }, [isResizing, onResizeEnd, onResizingChange, setSize])

  const handlePointerDown = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (disabled || event.button !== 0) return
      event.preventDefault()
      event.currentTarget.setPointerCapture?.(event.pointerId)
      dragStateRef.current = {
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
      setSize(defaultSize)
      onResizeEnd?.(defaultSize)
    },
    [defaultSize, disabled, onResizeEnd, onResizingChange, setSize]
  )

  return (
    // biome-ignore lint/a11y/useFocusableInteractive: Codex's left-sidebar instance intentionally omits keyboard-resize props and tabIndex.
    // biome-ignore lint/a11y/useKeyWithClickEvents: Source reset behavior is a pointer double-click (`click.detail === 2`).
    // biome-ignore lint/a11y/useSemanticElements: The recovered primitive is a div separator with a nested visual line, not an hr.
    <div
      role="separator"
      aria-orientation="vertical"
      className={cn(
        'electron-no-drag group absolute inset-y-0 right-0 z-20 hidden w-4 translate-x-2 touch-none select-none outline-none md:flex',
        'cursor-col-resize active:cursor-col-resize',
        disabled && 'pointer-events-none opacity-0'
      )}
      onClick={handleClick}
      onPointerDown={handlePointerDown}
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
