import { createContext, useContext, useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef } from 'react'
import type { NormalizedToolDisplay } from '@/shared/api/streaming'
import type { ToolActivityDetails } from './types'

/** An expanded single call uses its group's disclosure to show the result directly. */
export const ToolActivityHost = createContext<{
  direct: boolean
  initiallyExpanded: boolean
  timelineActive?: boolean
  foreground?: boolean
}>({ direct: false, initiallyExpanded: false })

export function modelActivityTitle(display: NormalizedToolDisplay | null | undefined, status: ToolActivityDetails['status'] | undefined): string | undefined {
  if (status !== 'inProgress' && status !== 'success') return undefined
  return display?.label_source === 'model' && display.state === (status === 'inProgress' ? 'running' : 'success')
    ? display.label?.trim() || undefined : undefined
}

/** Keep the result node when more calls join. Only an independently toggled result animates. */
export function ToolResultDisclosure({ open, finish, children, ...attributes }: ComponentPropsWithoutRef<'div'> & {
  open: boolean
  finish: () => void
}) {
  const { direct } = useContext(ToolActivityHost)
  const panel = useRef<HTMLDivElement>(null)
  const [retained, setRetained] = useState(open)
  useLayoutEffect(() => {
    const node = panel.current
    if (direct || !node) return
    if (open) setRetained(true)
    let current = true
    const complete = () => {
      if (!current) return
      if (!open) setRetained(false)
      finish()
    }
    const transitions = node.getAnimations?.() ?? []
    if (transitions.length) void Promise.allSettled(transitions.map(effect => effect.finished)).then(complete)
    else complete()
    return () => { current = false }
  }, [open, direct, finish])
  if (!open && !retained) return null
  return (
    <div {...attributes} ref={panel} data-tool-result-open={direct ? undefined : open}
      aria-hidden={direct ? undefined : !open} inert={direct || open ? undefined : true}>
      {children}
    </div>
  )
}
