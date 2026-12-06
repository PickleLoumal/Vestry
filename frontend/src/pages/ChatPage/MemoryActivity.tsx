import { Shimmer } from '@/components/ai-elements/shimmer'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { Chatting01Icon, Folder01Icon, PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { Trash2 } from '@/components/icons/AppIcons'
import { readableMemory } from '@/components/memory/MemoryContent'
import { MemoryTopicDiff } from '@/components/memory/MemoryTopicDiff'
import { countDiffLines } from '@/components/memory/memoryDiffPresentation'
import type { WikiTopicChange } from '@/shared/api/generated/model'
import { getSingularPatch } from '@pierre/diffs'
import { ChevronRightIcon, CommentaryBookIcon, CommentarySearchIcon } from '@/components/ui/Icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useMemoryWiki } from '@/hooks/useMemoryFiles'
import { useSessionTitles } from '@/hooks/useSessionTitles'
import { workStatusLabels } from './workActivity'
import { ToolActivityHost } from './ToolActivityHost'
import { type ReactNode, useContext, useId, useMemo, useState } from 'react'
import { useChatSourcePreview } from './ChatCsvPreview'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import type { ChatSourceBrowseEntry } from './chatSources'
import type { ToolActivityDetails } from './types'

const text = (value: unknown) => (typeof value === 'string' ? value.trim() : '')
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
const records = (value: unknown) => (Array.isArray(value) ? value.map(record) : [])
const conversationId = (path: string) => /^sessions\/(.+)\.jsonl$/.exec(path)?.[1]
const topicId = (path: string) => /^knowledge\/(.+)\.md$/.exec(path)?.[1]
const collectionName = (path: string) =>
  path.startsWith('sessions') ? 'past conversations' : 'memory topics'
const directories: Record<string, string> = {
  knowledge: 'Memory topics',
  sessions: 'Past conversations',
  notes: 'Memory notes',
}
const directoryName = (path: string) =>
  directories[path.replace(/\/$/, '')] ||
  path.split('/').filter(Boolean).at(-1)?.replaceAll(/[-_]/g, ' ') ||
  'Memory'

const verbs: Record<string, readonly [string, string]> = {
  save_page: ['Updating', 'Updated'],
  delete_page: ['Forgetting', 'Forgot'],
  search: ['Searching', 'Searched'],
  list: ['Browsing', 'Browsed'],
}
const organizationLabels: Record<string, string> = {
  queued: 'Memory update queued',
  preparing: 'Organizing memories',
  organizing: 'Organizing memories',
  reviewing: 'Organizing memories',
  publishing: 'Organizing memories',
  completed: 'Organized memories',
  failed: 'Memory update failed',
  cancelled: 'Memory update stopped',
}

/** One memory activity surface; source contents open in the existing source preview. */
export function MemoryActivity({
  toolName,
  metadata,
  details,
  isActive,
  leadingVisual,
}: {
  toolName: string
  metadata: Record<string, unknown>
  details: ToolActivityDetails | null
  isActive: boolean
  leadingVisual?: ReactNode
}) {
  const host = useContext(ToolActivityHost)
  const [expanded, setExpanded] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const panelId = useId()
  const layout = useChatScrollLayoutChange()
  const openSource = useChatSourcePreview()
  const { me } = useUserAuth()
  const args = record(details?.arguments ?? metadata.arguments)
  const operation = toolName.replace('memories_', '')
  const organization = operation === 'organize'
  const collection = operation === 'list' || operation === 'search'
  const edits = useMemo(
    () =>
      records(metadata.changes).map((value) => {
        const change = value as unknown as WikiTopicChange
        return { change, fileDiff: getSingularPatch(change.diff) }
      }),
    [metadata.changes]
  )
  const counts = edits.reduce(
    (total, { fileDiff }) => {
      const lines = countDiffLines(fileDiff)
      return {
        additions: total.additions + lines.additions,
        deletions: total.deletions + lines.deletions,
      }
    },
    { additions: 0, deletions: 0 }
  )
  const requestedPath = metadata.path ?? args.path
  const requestedPaths = Array.isArray(requestedPath)
    ? requestedPath.map(text).filter(Boolean)
    : [text(requestedPath)].filter(Boolean)
  const path =
    requestedPaths[0] ||
    (text(metadata.id) || text(args.page_id)
      ? `knowledge/${text(metadata.id) || text(args.page_id)}.md`
      : '')
  const rows = useMemo(() => {
    if (!collection) return [{ ...metadata, path }]
    const values = records(operation === 'list' ? metadata.entries : metadata.matches)
    // Search may return several excerpts from the same source; show the source once.
    return [...new Map(values.map((row) => [text(row.path), row])).values()]
  }, [collection, operation, metadata, path])
  const visibleRows = collection && !showAll ? rows.slice(0, 5) : rows
  const { data: sessions } = useSessionTitles(
    [
      ...(collection && !expanded ? [] : visibleRows),
      ...requestedPaths.map((path) => ({
        path,
        title: metadata.title || rows.find((row) => row.path === path)?.title,
      })),
    ].flatMap((row) => {
      const id = conversationId(text(row.path))
      return id && !text(row.title) ? [id] : []
    })
  )
  const needsTopics =
    ((!collection || expanded) &&
      visibleRows.some((row) => topicId(text(row.path)) && !text(row.title))) ||
    (Boolean(topicId(path)) && !text(metadata.title))
  const { data: wiki } = useMemoryWiki(needsTopics ? (me?.id ?? null) : null)
  const failed = details?.status === 'error' || (organization && metadata.stage === 'failed')
  const running = !failed && isActive && details?.status !== 'success'
  const labels = workStatusLabels()
  const [activeVerb, completedVerb] = operation === 'read' ? [labels.reading, labels.read] : verbs[operation] ?? ['Updating', 'Updated']
  const verb = running
    ? activeVerb
    : operation === 'save_page' && edits[0]?.change.kind === 'added'
      ? 'Created'
      : completedVerb
  const queries = (
    Array.isArray(metadata.queries)
      ? metadata.queries
      : Array.isArray(args.queries)
        ? args.queries
        : []
  )
    .map(text)
    .filter(Boolean)
  const target =
    requestedPaths.length > 1
      ? `${requestedPaths.length} ${collectionName(path)}`
      : conversationId(path) || topicId(path)
        ? sourceFor({ path, title: metadata.title }).title
        : collectionName(path)
  const role = text(metadata.role) || text(args.role)
  const label = failed
    ? organization ? 'Memory update failed' : 'Memory action failed'
    : organization
      ? running
        ? 'Organizing memories'
        : organizationLabels[text(metadata.stage)] || 'Memory update queued'
      : operation === 'search' && role && !queries.length
        ? `${verb} ${role === 'user' ? 'your' : 'assistant'} messages in ${target}`
        : operation === 'search' && queries.length
          ? `${verb} for ${queries.join(' · ')} in ${target}`
          : `${verb} ${target}`

  function sourceFor(row: Record<string, unknown>): ChatSourceBrowseEntry {
    const sourcePath = text(row.path)
    const session = conversationId(sourcePath)
    const topic = topicId(sourcePath)
    const snapshot = readableMemory(text(row.content) || text(row.body), sourcePath)
    const page = wiki?.pages.find((page) => page.id === topic)
    const title =
      text(row.title) ||
      (session ? sessions?.titles?.[session] : null) ||
      page?.title ||
      snapshot.title ||
      (session
        ? 'Past conversation'
        : row.entry_type === 'directory'
          ? directoryName(sourcePath)
          : 'Memory')
    const complete =
      !collection && row.truncated !== true && (Number(row.start_line_number) || 1) === 1
    return {
      kind: session ? 'conversation' : 'memory',
      domain: session ? 'Past conversation' : 'Memory',
      referenceId: session || topic || sourcePath,
      title,
      url: session
        ? `/chat?session=${encodeURIComponent(session)}`
        : `/memory?topic=${encodeURIComponent(topic || sourcePath)}`,
      ...(complete && snapshot.body
        ? { body: snapshot.body, summary: snapshot.summary, sources: snapshot.sources }
        : {}),
    }
  }
  function sourceLabel(row: Record<string, unknown>, caption?: ReactNode) {
    const source = sourceFor(row)
    const canOpen =
      openSource &&
      row.entry_type !== 'directory' &&
      operation !== 'delete_page' &&
      Boolean(conversationId(text(row.path)) || topicId(text(row.path)))
    return canOpen ? (
      <button
        type="button"
        aria-label={`Preview ${source.title}`}
        className="min-w-0 truncate text-left vcw-source-name"
        onClick={() => openSource(source)}
      >
        {caption ?? source.title}
      </button>
    ) : (
      <span className="min-w-0 truncate vcw-source-name">{caption ?? source.title}</span>
    )
  }
  const error =
    text(details?.error) ||
    text(record(details?.error).message) ||
    text(metadata.error_message) ||
    (organization ? text(metadata.detail) : '') ||
    text(details?.summary) ||
    text(metadata.summary)
  const hasDetails =
    !failed &&
    !running &&
    (edits.length > 0 || (collection && (rows.length > 0 || details?.status === 'success')))
  const actionLabel = collection ? label : `${verb} ${sourceFor(rows[0]).title}`
  if (host.direct && operation === 'read') {
    return <div className="vcw-activity-detail-rail" data-memory-activity>
      {failed ? <p role="alert">{error || 'Could not read memory.'}</p> : sourceLabel(rows[0])}
    </div>
  }
  const header = (
    <>
      {operation === 'search' ? (
        <CommentarySearchIcon className="vcw-activity-icon" />
      ) : operation === 'save_page' ? (
        <NavigationIcon
          icon="pencil"
          classicIcon={PencilEdit02Icon}
          weight="light"
          size={16}
          className="vcw-activity-icon"
          aria-hidden
        />
      ) : operation === 'delete_page' ? (
        <Trash2 className="vcw-activity-icon" aria-hidden />
      ) : (
        (leadingVisual ?? <CommentaryBookIcon className="vcw-activity-icon" />)
      )}
      {running ? (
        collection || organization
          ? <Shimmer as="span" cadenced>{label}</Shimmer>
          : sourceLabel(rows[0], <Shimmer as="span" cadenced>{actionLabel}</Shimmer>)
      ) : (
        <span className="min-w-0 truncate text-subtle">
          {failed || collection || organization ? label : verb}
        </span>
      )}
      {collection && rows.length > 0 && <span className="text-subtle">· {rows.length}</span>}
      {!collection && hasDetails && (
        <>
          <span className="min-w-0 truncate vcw-source-name">
            {sourceFor(rows[0]).title}
          </span>
          <span className="shrink-0 tabular-nums text-subtle">+{counts.additions}</span>
          <span className="shrink-0 tabular-nums text-subtle">−{counts.deletions}</span>
        </>
      )}
      {hasDetails && (
        <ChevronRightIcon
          className={`size-3 shrink-0 text-subtle ${expanded ? 'rotate-90' : ''}`}
        />
      )}
    </>
  )
  return (
    <div className="vestry-type-normal flex min-w-0 flex-col" data-memory-activity>
      {hasDetails ? (
        <button
          type="button"
          className="group flex min-w-0 items-center gap-1.5 text-left"
          aria-label={actionLabel}
          aria-expanded={expanded}
          aria-controls={panelId}
          onClick={() => {
            layout.beginLayoutChange({
              source: 'tool-row',
              action: expanded ? 'collapse' : 'expand',
              targetId: panelId,
              label,
            })
            setExpanded(!expanded)
          }}
        >
          {header}
        </button>
      ) : (
        <div className="flex min-w-0 items-center gap-1.5">
          {header}
          {!running && !collection && !organization && sourceLabel(rows[0])}
        </div>
      )}
      {failed && (
        <p role="alert" className="vcw-activity-detail-rail text-red-ink">
          {error || 'Could not complete this memory action.'}
        </p>
      )}
      {hasDetails && (
        <CommentaryDisclosure
          id={panelId}
          open={expanded}
          onAnimationComplete={layout.finishLayoutChange}
        >
          {expanded && edits.length > 0 ? (
            <div className="vcw-activity-detail-rail min-w-0 space-y-2 pb-1">
              {edits.map(({ change, fileDiff }) => (
                <MemoryTopicDiff key={change.id} change={change} fileDiff={fileDiff} />
              ))}
            </div>
          ) : (
            expanded && (
              <div className="vcw-activity-detail-rail flex min-w-0 flex-col gap-2 pb-1">
                <ul
                  className="space-y-1"
                  aria-label={operation === 'search' ? 'Memory search results' : 'Memory sources'}
                >
                  {visibleRows.map((row) => (
                    <li key={text(row.path)} className="flex min-w-0 items-center gap-2">
                      {conversationId(text(row.path)) ? (
                        <NavigationIcon
                          icon="social"
                          classicIcon={Chatting01Icon}
                          weight="light"
                          size={16}
                          className="shrink-0 text-subtle"
                          aria-hidden
                        />
                      ) : row.entry_type === 'directory' ? (
                        <NavigationIcon
                          icon={Folder01Icon}
                          weight="light"
                          size={16}
                          className="shrink-0 text-subtle"
                          aria-hidden
                        />
                      ) : (
                        <CommentaryBookIcon className="vcw-activity-icon" />
                      )}
                      {sourceLabel(row)}
                    </li>
                  ))}
                </ul>
                {rows.length === 0 && (
                  <p className="text-subtle">
                    {operation === 'search' ? 'No matching memories.' : 'No memories found.'}
                  </p>
                )}
                {!showAll && rows.length > 5 && (
                  <button
                    type="button"
                    className="self-start text-subtle"
                    onClick={() => setShowAll(true)}
                  >
                    Show {rows.length - 5} more
                  </button>
                )}
              </div>
            )
          )}
        </CommentaryDisclosure>
      )}
    </div>
  )
}
