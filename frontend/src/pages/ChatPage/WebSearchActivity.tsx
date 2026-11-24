import { SourceFavicon } from '@/components/widgets/SourceFavicon'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { ChevronRightIcon, CommentaryGlobeIcon } from '@/components/ui/Icons'
import { useId, useState } from 'react'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import type { WorkActivityItem } from './types'

/** Resolve historical page reads and current research calls to the same activity. */
export function webToolAction(name: string | null | undefined, args: unknown): 'search' | 'open_page' | null {
  const tool = name?.split('.').pop()
  if (tool === 'web_fetch') return 'open_page'
  if (tool !== 'web_search') return null
  return args && typeof args === 'object' && 'url' in args && typeof args.url === 'string'
    ? 'open_page' : 'search'
}

/** Search action and sources share one disclosure; there is no generic tool wrapper. */
export function WebSearchActivity({ item, active }: { item: WorkActivityItem; active: boolean }) {
  const [expanded, setExpanded] = useState(false)
  const [showAllSources, setShowAllSources] = useState(false)
  const panelId = useId()
  const layout = useChatScrollLayoutChange()
  const details = item.details
  const queries = [
    ...new Set(
      [details?.query, ...(details?.queries ?? [])].filter((query): query is string =>
        Boolean(query?.trim())
      )
    ),
  ]
  const target = queries.join(' · ') || details?.url || 'the web'
  const verb =
    item.status === 'failed'
      ? details?.action === 'open_page' ? 'Could not read' : 'Search failed'
      : details?.action === 'open_page'
        ? item.status === 'started'
          ? 'Reading'
          : 'Read'
        : details?.action === 'find_in_page'
          ? item.status === 'started'
            ? 'Finding'
            : 'Found'
          : item.status === 'started'
            ? 'Searching'
            : 'Searched'
  const label = `${verb} ${details?.pattern || target}`
  const sources = [
    ...new Map((details?.sources ?? []).map((source) => [source.url, source])).values(),
  ]
  const hasDetails = sources.length > 0 || Boolean(details?.error)
  const contents = (
    <>
      <CommentaryGlobeIcon className="vcw-activity-icon" />
      {active && item.status === 'started' ? (
        <Shimmer as="span" cadenced>
          {verb}
        </Shimmer>
      ) : (
        <span className="shrink-0">{verb}</span>
      )}
      <span className="min-w-0 truncate text-strong">{details?.pattern || target}</span>
      {hasDetails && (
        <ChevronRightIcon className={`size-3 shrink-0 ${expanded ? 'rotate-90' : ''}`} />
      )}
    </>
  )
  return (
    <div className="vestry-type-normal flex min-w-0 flex-col" data-web-search-activity>
      {hasDetails ? (
        <button
          type="button"
          className="vestry-type-normal flex min-w-0 items-center gap-1.5 text-left text-subtle"
          aria-label={label}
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
          {contents}
        </button>
      ) : (
        <div className="flex min-w-0 items-center gap-1.5 text-subtle">{contents}</div>
      )}
      {hasDetails && (
        <CommentaryDisclosure
          id={panelId}
          open={expanded}
          onAnimationComplete={layout.finishLayoutChange}
        >
          {expanded && (
            <div className="vestry-type-normal flex min-w-0 flex-col gap-2 pl-6 pb-1">
              {details?.error && <p role="alert">{details.error}</p>}
              <ul className="space-y-2">
                {(showAllSources ? sources : sources.slice(0, 3)).map((source) => {
                  let href: string | undefined
                  let host = source.source ?? source.url
                  try {
                    const url = new URL(source.url)
                    if (['https:', 'http:'].includes(url.protocol)) href = url.href
                    host = url.hostname.replace(/^www\./, '')
                  } catch {
                    /* A non-URL source remains readable. */
                  }
                  return (
                    <li key={source.url} className="flex min-w-0 items-center gap-2">
                      <SourceFavicon domain={href ?? host} className="shrink-0" />
                      {href ? (
                        <a
                          className="min-w-0 truncate text-strong hover:underline"
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          {source.title || host}
                        </a>
                      ) : (
                        <span className="min-w-0 truncate">{source.title || host}</span>
                      )}
                      <span className="max-w-[35%] shrink-0 truncate text-subtle">{host}</span>
                    </li>
                  )
                })}
              </ul>
              {!showAllSources && sources.length > 3 && (
                <button
                  type="button"
                  className="self-start text-left text-inherit"
                  onClick={() => {
                    setShowAllSources(true)
                  }}
                >
                  +{sources.length - 3} more
                </button>
              )}
            </div>
          )}
        </CommentaryDisclosure>
      )}
    </div>
  )
}
