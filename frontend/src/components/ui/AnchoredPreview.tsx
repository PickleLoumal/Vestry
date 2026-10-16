import { cn } from '@/lib/utils'
import {
  type Placement,
  autoUpdate,
  flip,
  offset,
  shift,
  useFloating,
} from '@floating-ui/react-dom'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import './anchored-preview.css'

/** Shared with ChatNavigationRail: update the anchor without replacing the surface. */
export function AnchoredPreview({
  id,
  anchor,
  children,
  className,
  placement = 'right',
  gap = 0,
}: {
  id: string
  anchor: HTMLElement
  children: ReactNode
  className?: string
  placement?: Placement
  gap?: number
}) {
  const { refs, floatingStyles } = useFloating({
    elements: { reference: anchor },
    placement,
    middleware: [offset(gap), flip({ padding: 8 }), shift({ padding: 8 })],
    whileElementsMounted: autoUpdate,
  })
  return createPortal(
    <div
      ref={refs.setFloating}
      id={id}
      role="tooltip"
      className={cn('vestry-anchored-preview', className)}
      style={floatingStyles}
    >
      {children}
    </div>,
    document.body
  )
}
