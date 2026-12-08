import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { workStatusLabels } from './workActivity'
import { createContext, useContext, useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef } from 'react'
import type { NormalizedToolDisplay } from '@/shared/api/streaming'
import type { describeActivity } from './toolActivityDescription'
import type { ToolActivityDetails } from './types'

/** An expanded single call uses its group's disclosure to show the result directly. */
export const ToolActivityHost = createContext<{
  direct: boolean
  initiallyExpanded: boolean
  timelineActive?: boolean
  foreground?: boolean
  receipt?: ReturnType<typeof describeActivity>
}>({ direct: false, initiallyExpanded: false })

export function modelActivityTitle(display: NormalizedToolDisplay | null | undefined, status: ToolActivityDetails['status'] | undefined): string | undefined {
  return status === 'inProgress' && display?.state === 'running' && display.label_source === 'model'
    ? display.label?.trim() || undefined : undefined
}

export function ActivityArtifacts({ artifacts }: Pick<ToolActivityDetails, 'artifacts'>) {
  if (!artifacts?.length) return null
  const h = workStatusLabels().table
  return <VestryDataTable activity aria-label={h.file}>
    <thead><tr><th scope="col">{h.file}</th><th scope="col">{h.type}</th></tr></thead>
    <tbody>{artifacts.map(artifact => <tr key={artifact.artifact_id}>
      <th scope="row">{artifact.name}</th><td>{artifact.kind}</td>
    </tr>)}</tbody>
  </VestryDataTable>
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
