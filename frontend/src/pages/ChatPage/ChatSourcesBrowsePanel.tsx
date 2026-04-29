export interface ChatSourceBrowseEntry {
  url: string
  domain: string
  title: string | null
}

function faviconUrl(domain: string): string {
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=32`
}

interface ChatSourcesBrowsePanelProps {
  entries: ChatSourceBrowseEntry[]
  /** User prompt for the latest assistant turn (shown when there are no sources). */
  turnUserPrompt?: string
}

/**
 * Links-style list for the Sources transcript tab (light theme, Perplexity-inspired rows).
 */
export function ChatSourcesBrowsePanel({ entries, turnUserPrompt }: ChatSourcesBrowsePanelProps) {
  if (entries.length === 0) {
    const label = turnUserPrompt?.trim() || '—'
    return (
      <p className="text-[13px] leading-normal text-zinc-500">
        No web sources for:{' '}
        <span className="font-medium text-zinc-800">{label}</span>
      </p>
    )
  }

  return (
    <div className="mx-auto max-w-3xl pb-32 pt-2">
      <p className="mb-6 text-[11px] font-medium uppercase tracking-wide text-zinc-400">
        Sources ({entries.length})
      </p>
      <ul className="flex flex-col gap-8">
        {entries.map((entry) => (
          <li key={entry.url} className="flex gap-4 border-b border-zinc-100 pb-8 last:border-0">
            <div className="min-w-0 flex-1">
              <div className="mb-1 flex items-center gap-2">
                <img
                  src={faviconUrl(entry.domain)}
                  alt=""
                  className="size-4 shrink-0 rounded-sm bg-white"
                  onError={(event) => {
                    ;(event.target as HTMLImageElement).style.visibility = 'hidden'
                  }}
                />
                <span className="text-[12px] text-zinc-600">{entry.domain}</span>
              </div>
              <p className="mb-1 truncate font-mono text-[11px] text-zinc-400">{entry.url}</p>
              <a
                href={entry.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-[15px] font-medium text-zinc-900 hover:underline"
              >
                {entry.title?.trim() || entry.domain}
              </a>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
