import { Shimmer } from '@/components/ai-elements/shimmer'
import { readableMemory } from '@/components/memory/MemoryContent'
import { CommentaryBookIcon } from '@/components/ui/Icons'
import { useMemo, type ReactNode } from 'react'
import { useChatSourcePreview } from './ChatCsvPreview'
import type { ChatSourceBrowseEntry } from './chatSources'
import type { ToolActivityDetails } from './types'

const text = (value: unknown) => typeof value === 'string' ? value : ''
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}

export function MemoryReadActivity({ metadata, details, isActive, leadingVisual }: {
  metadata: Record<string, unknown>
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
}) {
  const path = text(metadata.path) || text(record(details?.arguments).path) || text(record(metadata.arguments).path)
  const content = text(metadata.content)
  const storedTitle = text(metadata.title)
  const snapshot = useMemo(() => readableMemory(content, path), [content, path])
  const title = storedTitle || snapshot.title || /^#\s+(.+)$/m.exec(content)?.[1].trim()
    || path.split('/').pop()?.replace(/\.md$/, '') || 'memory'
  const openSource = useChatSourcePreview()
  const conversation = path.startsWith('sessions/') && path.endsWith('.jsonl')
  const topic = path.startsWith('knowledge/') && path.endsWith('.md')
  const referenceId = conversation ? path.slice(9, -6) : topic ? path.slice(10, -3) : path
  const source: ChatSourceBrowseEntry = {
    url: conversation ? `/chat?session=${encodeURIComponent(referenceId)}` : `/memory?topic=${encodeURIComponent(referenceId)}`,
    domain: conversation ? 'Past conversation' : 'Memory',
    kind: conversation ? 'conversation' : 'memory',
    referenceId,
    title,
    // Partial topic reads should open the complete page through the existing preview.
    ...(!topic || (metadata.truncated !== true && (Number(metadata.start_line_number) || 1) === 1)
      ? { body: snapshot.body || undefined, summary: snapshot.summary, sources: snapshot.sources } : {}),
  }
  const failed = details?.status === 'error'
  const running = !failed && isActive && details?.status !== 'success'
  const verb = failed ? 'Failed to read' : running ? 'Reading' : 'Read'
  return <div className="vestry-type-normal min-w-0">
    <div className="flex min-w-0 items-center gap-1.5">
      {leadingVisual ?? <CommentaryBookIcon className="vcw-activity-icon" />}
      {running ? <Shimmer as="span" cadenced>{verb}</Shimmer> : <span className="shrink-0 text-subtle">{verb}</span>}
      {openSource && path ? <button type="button" title={title} aria-label={`Preview ${title}`}
        className="min-w-0 truncate text-left text-strong hover:underline underline-offset-4"
        onClick={() => openSource(source)}>{title}</button>
        : <span className="min-w-0 truncate text-strong" title={title}>{title}</span>}
    </div>
    {failed && <p className="vcw-activity-detail-rail text-red-ink">{text(details?.error) || text(record(details?.error).message) || 'Could not read this memory.'}</p>}
  </div>
}
