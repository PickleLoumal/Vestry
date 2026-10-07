import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { useMemoryFile } from '@/hooks/useMemoryFiles'
import type { WikiPage, WikiSource } from '@/shared/api/generated/model'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ConversationSourceLink } from './ConversationSourceLink'
import { MemoryContent } from './MemoryContent'

export function MemoryTopicHeading({ title, updatedAt }: { title: string; updatedAt?: string }) {
  return (
    <div className="min-w-0">
      <h1 className="text-2xl font-medium tracking-[-0.03em]">{title}</h1>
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
}: {
  page: Pick<WikiPage, 'body' | 'sources'> & Partial<Pick<WikiPage, 'title'>>
  pages: Pick<WikiPage, 'id' | 'title'>[]
  onOpenTopic: (id: string) => void
  onOpenSource: (source: WikiSource) => void
}) {
  // Older pages repeated their title. Preserve all actual content headings.
  const lines = page.body.split('\n')
  if (page.title && lines[0]?.replace(/^#\s+/, '').trim() === page.title.trim()) {
    lines.shift()
  }
  const body = lines
    .join('\n')
    .replace(
      /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g,
      (_, id, label) => {
        const target = pages.find((p) => p.id === id)
        return target
          ? `[${label ?? target.title}](#topic=${encodeURIComponent(id)})`
          : label ?? id
      }
    )
    .replace(/\[cite:(\d+)\]/g, (_, n) => `[${n}](#evidence=${Number(n) - 1})`)
  return (
    <article
      aria-label="Memory content"
      className="prose prose-zinc w-full max-w-[45rem] text-[15px] leading-7 prose-headings:font-medium prose-headings:tracking-tight prose-a:text-foreground prose-a:underline-offset-4"
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => <h2>{children}</h2>,
          a: ({ href, children }) =>
            href?.startsWith('#topic=') ? (
              <button
                type="button"
                className="inline cursor-pointer rounded bg-muted px-1 text-left underline decoration-border underline-offset-4 hover:bg-muted/70"
                onClick={() => onOpenTopic(decodeURIComponent(href.slice(7)))}
              >
                {children}
              </button>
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
              <a href={href}>{children}</a>
            ),
        }}
      >
        {body}
      </ReactMarkdown>
    </article>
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
    <Dialog
      open={source !== null}
      onOpenChange={(value) => {
        if (!value) onClose()
      }}
    >
      <DialogContent className="max-w-2xl" showClose aria-describedby={undefined}>
        <DialogTitle>{source?.label ?? 'Source'}</DialogTitle>
        {source?.path.startsWith('sessions/') && source.path.endsWith('.jsonl') && (
          <ConversationSourceLink sessionId={source.path.slice(9, -6)} />
        )}
        <div className="max-h-[65vh] overflow-y-auto whitespace-pre-wrap text-sm leading-7">
          {evidence.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : evidence.error ? (
            <p role="alert">
              Could not load this source.{' '}
              <Button variant="ghost" onClick={() => void evidence.refetch()}>
                Retry
              </Button>
            </p>
          ) : (
            <MemoryContent content={evidence.data?.content ?? ''} path={source?.path ?? ''} />
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
