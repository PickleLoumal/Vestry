import { Shimmer } from '@/components/ai-elements/shimmer'
import { CommentaryBookIcon } from '@/components/ui/Icons'
import type { ReactNode } from 'react'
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
  const openSource = useChatSourcePreview()
  const args = record(details?.arguments ?? metadata.arguments)
  const id = text(metadata.skill_id) || text(args.skill)
  const display = record(metadata.display)
  const title = text(metadata.display_name) || text(display.user_facing_name) || id || 'Skill'
  const resource = text(metadata.resource) || text(args.resource) || 'SKILL.md'
  const failed = details?.status === 'error'
  const running = !failed && isActive && details?.status !== 'success'
  const verb = failed ? 'Failed to learn' : running ? 'Learning' : 'Learned'
  return <div className="vestry-type-normal min-w-0">
    <div className="flex min-w-0 items-center gap-1.5 text-[color:var(--vcw-body)]">
      {leadingVisual ?? <CommentaryBookIcon className="vcw-activity-icon" />}
      {running ? <Shimmer as="span" cadenced>{verb}</Shimmer> : <span className="shrink-0">{verb}</span>}
      {openSource && id ? <button type="button" className="min-w-0 truncate text-left text-foreground hover:underline underline-offset-4"
        title={title} aria-label={`Preview ${title}`} onClick={() => openSource({
          kind: 'skill', domain: 'Skill', title, referenceId: id, resource,
          url: `/skills/${encodeURIComponent(id)}/${resource.split('/').map(encodeURIComponent).join('/')}`,
          body: text(metadata.protocol_markdown) || undefined,
        })}>{title}</button> : <span className="min-w-0 truncate text-foreground">{title}</span>}
    </div>
    {failed && <p className="vcw-activity-detail-rail text-red-ink">{text(details?.error) || text(record(details?.error).message) || text(details?.summary)}</p>}
  </div>
}
