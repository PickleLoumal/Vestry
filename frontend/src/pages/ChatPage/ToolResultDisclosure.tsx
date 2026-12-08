import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { workStatusLabels } from './workActivity'
import { useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef } from 'react'
import type { ToolActivityDetails } from './types'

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

export function ToolResultDisclosure({ open, finish, children, ...attributes }: ComponentPropsWithoutRef<'div'> & {
  open: boolean
  finish: () => void
}) {
  const panel = useRef<HTMLDivElement>(null)
  const [retained, setRetained] = useState(open)
  useLayoutEffect(() => {
    const node = panel.current
    if (!node) return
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
  }, [open, finish])
  if (!open && !retained) return null
  return (
    <div {...attributes} ref={panel} data-tool-result-open={open}
      aria-hidden={!open} inert={open ? undefined : true}>
      {children}
    </div>
  )
}
