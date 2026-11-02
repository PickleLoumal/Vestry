import { MemorySourceDialogView } from './MemorySourceDialogView'
import { cn } from '@/lib/utils'
import { WorkspacePageTitle } from '@/components/common/WorkspacePageTitle'
import { useMemoryFile } from '@/hooks/useMemoryFiles'
import type { WikiPage, WikiSource } from '@/shared/api/generated/model'
import { remarkMemoryRevision } from './memoryMarkdownRevision'
import { MemoryMarkdownLink, MemoryMarkdownRenderer } from './MemoryMarkdownRenderer'

export function MemoryTopicHeading({ title, updatedAt }: { title: string; updatedAt?: string }) {
  return (
    <div className="min-w-0">
      <WorkspacePageTitle>{title}</WorkspacePageTitle>
      {updatedAt && (
        <p className="mt-2 text-sm leading-6 text-muted-foreground">
          <time dateTime={updatedAt}>Updated {new Date(updatedAt).toLocaleDateString()}</time>
        </p>
      )}
    </div>
  )
}

export function MemoryTopicBody({
  page,
  pages,
  onOpenTopic,
  onOpenSource,
  previousBody,
  className,
  previousSources = [],
}: {
  page: Pick<WikiPage, 'body' | 'sources'> & Partial<Pick<WikiPage, 'title'>>
  pages: Pick<WikiPage, 'id' | 'title'>[]
  onOpenTopic: (id: string) => void
  onOpenSource: (source: WikiSource) => void
  className?: string
  previousBody?: string
  previousSources?: WikiSource[]
}) {
  function prepare(markdown: string, previous = false) {
    // Older pages repeated their title. Preserve all actual content headings.
    const lines = markdown.split('\n')
    if (page.title && lines[0]?.replace(/^#\s+/, '').trim() === page.title.trim()) {
      lines.shift()
    }
    return lines
      .join('\n')
      .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_, id, label) => {
        const target = pages.find((p) => p.id === id)
        return target
          ? `[${label ?? target.title}](#topic=${encodeURIComponent(id)})`
          : (label ?? id)
      })
      .replace(/\[cite:(\d+)\]/g, (_, n) => {
        const index = Number(n) - 1
        if (!previous) return `[${n}](#evidence=${index})`
        const source = previousSources[index]
        const currentIndex = (page.sources ?? []).findIndex(
          (item) =>
            source &&
            item.path === source.path &&
            item.line_start === source.line_start &&
            item.line_end === source.line_end &&
            item.label === source.label
        )
        return currentIndex >= 0 && page.body.includes(`[cite:${currentIndex + 1}]`)
          ? `[${currentIndex + 1}](#evidence=${currentIndex})`
          : `[${n}](#removed-evidence=${index})`
      })
  }
  const body = prepare(page.body)
  return (
    <MemoryMarkdownRenderer
      className={cn('w-full max-w-[45rem]', className)}
      remarkPlugins={
        previousBody === undefined ? [] : [[remarkMemoryRevision, prepare(previousBody, true)]]
      }
      components={{
        a: ({ node: _node, href, children, ...props }) =>
          href?.startsWith('#topic=') ? (
            <button
              type="button"
              className="inline cursor-pointer rounded bg-muted px-1 text-left underline decoration-border underline-offset-4 hover:bg-muted/70"
              onClick={() => onOpenTopic(decodeURIComponent(href.slice(7)))}
            >
              {children}
            </button>
          ) : href?.startsWith('#removed-evidence=') ? (
            <span
              className="mx-0.5 inline text-xs text-muted-foreground"
              title={previousSources[Number(href.slice(18))]?.label}
            >
              <sup>{children}</sup>
            </span>
          ) : href?.startsWith('#evidence=') ? (
            <button
              type="button"
              className="mx-0.5 inline text-xs text-muted-foreground hover:text-foreground"
              aria-label={`Open source ${Number(href.slice(10)) + 1}`}
              onClick={() => {
                const source = page.sources?.[Number(href.slice(10))]
                if (source) onOpenSource(source)
              }}
            >
              <sup>{children}</sup>
            </button>
          ) : (
            <MemoryMarkdownLink {...props} href={href}>
              {children}
            </MemoryMarkdownLink>
          ),
      }}
    >
      {body}
    </MemoryMarkdownRenderer>
  )
}

export function MemorySourceDialog({
  userId,
  source,
  onClose,
}: {
  userId: string | null
  source: WikiSource | null
  onClose: () => void
}) {
  const evidence = useMemoryFile(userId, source?.path ?? null, source?.line_start, source?.line_end)
  return (
    <MemorySourceDialogView
      source={source}
      onClose={onClose}
      content={evidence.data?.content}
      isPending={evidence.isPending}
      isError={evidence.isError}
      onRetry={() => void evidence.refetch()}
      errorMessage="Could not load this source."
    />
  )
}
