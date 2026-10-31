import { Shimmer } from '@/components/ai-elements/shimmer'
import { WorkspaceIcon } from '@/components/chat-workspace/WorkspaceChrome'
import { useChatFilePreview, useChatWorkspaceFile } from './ChatCsvPreview'
import type { ToolActivityDetails } from './types'

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const rows = (value: unknown) => Array.isArray(value) ? value.map(record) : []
const text = (value: unknown) => typeof value === 'string' ? value : ''
const pageNumber = (value: unknown): number | undefined =>
  typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : undefined

function pageRanges(values: number[]) {
  const sorted = [...new Set(values)].sort((a, b) => a - b)
  const ranges: string[] = []
  for (let index = 0; index < sorted.length; index++) {
    const start = sorted[index]
    let end = start
    while (sorted[index + 1] === end + 1) end = sorted[++index]
    ranges.push(start === end ? String(start) : `${start}–${end}`)
  }
  return ranges.join(', ')
}

/** A PDF activity records the action and page range; document content lives in the preview. */
export function PdfActivity({ details, isActive }: { details: ToolActivityDetails | null; isActive: boolean }) {
  const input = record(details?.arguments)
  const output = record(details?.output)
  const file = useChatWorkspaceFile(text(output.source_id) || text(input.source_id))
  const openFile = useChatFilePreview()
  const name = (text(output.name) || file?.name || 'PDF').split(/[\\/]/).pop() || 'PDF'
  const action = text(output.action) || text(input.action) || 'read'
  const failed = details?.status === 'error'
  const running = !failed && details?.status !== 'success'
  const verbs = {
    read: ['Reading', 'Read', 'read'], inspect: ['Inspecting', 'Inspected', 'inspect'],
    search: ['Searching', 'Searched', 'search'], view: ['Viewing', 'Viewed', 'view'],
  }[action] ?? ['Reading', 'Read', 'read']
  const verb = failed ? `Failed to ${verbs[2]}` : verbs[running ? 0 : 1]
  const pages = rows(output.pages)
  const actualPages = [...pages, ...rows(output.page_views)]
    .flatMap(page => pageNumber(page.page) ? [page.page as number] : [])
  const start = pageNumber(input.start_page) ?? 1
  const requestedEnd = pageNumber(input.end_page)
  const end = action === 'search'
    ? Math.min(requestedEnd ?? pageNumber(output.page_count) ?? start,
        pageNumber(output.next_page) ? (output.next_page as number) - 1 : Infinity)
    : requestedEnd ?? (action === 'inspect' ? pageNumber(output.page_count) : undefined)
  const range = actualPages.length ? pageRanges(actualPages)
    : end ? (end === start ? String(start) : `${start}–${end}`)
      : ['inspect', 'search'].includes(action) ? `${start} onward` : String(start)
  const query = action === 'search' ? text(input.query) : ''
  const pageLabel = `${actualPages.length === 1 || range === String(start) ? 'Page' : 'Pages'} ${range}`
  const label = `${verb} ${name} ${pageLabel}${query ? ` “${query}”` : ''}`
  const error = text(details?.error) || text(record(details?.error).message)
    || (failed && details?.summary !== 'Uploaded PDF source' ? text(details?.summary) : '')
  return <div className="vestry-type-normal flex min-w-0 flex-col">
    <div className="flex min-w-0 items-center gap-1.5" aria-label={label}>
      <WorkspaceIcon name="pdf" className="size-4 shrink-0 scale-125" />
      {running && isActive ? <Shimmer as="span" cadenced>{verb}</Shimmer> : <span className="shrink-0 text-subtle">{verb}</span>}
      {file && openFile
        ? <button type="button" title={name} aria-label={`Preview ${name}`}
            className="min-w-0 truncate text-left text-strong hover:underline underline-offset-4"
            onClick={() => openFile(file)}>{name}</button>
        : <span className="min-w-0 truncate text-strong" title={name}>{name}</span>}
      <span className="shrink-0 text-subtle">{pageLabel}</span>
      {query && <span className="min-w-0 truncate text-subtle" title={query}>“{query}”</span>}
    </div>
    {failed && <p className="vcw-activity-detail-rail text-red-ink">{error || `Could not ${verbs[2]} ${name}.`}</p>}
  </div>
}
