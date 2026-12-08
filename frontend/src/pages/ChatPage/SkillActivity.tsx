import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { workStatusLabels } from './workActivity'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { CommentaryBookIcon } from '@/components/ui/Icons'
import { useContext, type ReactNode } from 'react'
import { skillReadDescription } from './toolActivityDescription'
import { ToolActivityHost } from './ToolActivityHost'
import { useChatSourcePreview } from './ChatCsvPreview'
import type { ToolActivityDetails } from './types'

const text = (value: unknown) => typeof value === 'string' ? value : ''
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}

export function SkillActivity({ metadata, details, isActive, leadingVisual }: {
  metadata: Record<string, unknown>
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
}) {
  const { direct } = useContext(ToolActivityHost)
  const openSource = useChatSourcePreview()
  const phase = details?.status ?? (isActive ? 'inProgress' : 'unknown')
  const error = phase === 'error' && (text(details?.error) || text(record(details?.error).message) || text(details?.summary))
  const running = phase === 'inProgress'
  const { id, resource, title, verb } = skillReadDescription(details?.arguments ?? metadata.arguments,
    metadata, phase, text(record(metadata.display).user_facing_name))
  const caption = running && !direct ? <Shimmer as="span" cadenced>{`${verb} ${title}`}</Shimmer> : title
  return <div className="vestry-type-normal min-w-0">
    <div className="flex min-w-0 items-center gap-1.5 text-[color:var(--vcw-body)]">
      {!direct && (leadingVisual ?? <CommentaryBookIcon className="vcw-activity-icon" />)}
      {!direct && !running && <span className="shrink-0">{verb}</span>}
      {openSource && id ? <button type="button" className="min-w-0 truncate text-left vcw-source-name"
        title={title} aria-label={`Preview ${title}`} onClick={() => openSource({
          kind: 'skill', domain: 'Skill', title, referenceId: id, resource,
          url: `/skills/${encodeURIComponent(id)}/${resource.split('/').map(encodeURIComponent).join('/')}`,
          body: text(metadata.protocol_markdown) || undefined,
        })}>{caption}</button> : <span className="min-w-0 truncate vcw-source-name">{caption}</span>}
    </div>
    {error && <VestryDataTable activity aria-label={workStatusLabels().table.error}>
      <tbody><tr><th scope="row">{workStatusLabels().table.error}</th><td>{error}</td></tr></tbody>
    </VestryDataTable>}
  </div>
}
