import { answerPresentation } from '@/components/widgets/answerPresentation'
import { motion, useReducedMotion } from 'framer-motion'
import { memo, useDeferredValue, useMemo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

const MARKDOWN_PLUGINS = [remarkGfm]

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children }) => <p className={answerPresentation.paragraph}>{children}</p>,
  h1: ({ children }) => <h1 className={answerPresentation.heading1}>{children}</h1>,
  h2: ({ children }) => <h2 className={answerPresentation.heading2}>{children}</h2>,
  h3: ({ children }) => <h3 className={answerPresentation.heading3}>{children}</h3>,
  h4: ({ children }) => <h4 className={answerPresentation.heading4}>{children}</h4>,
  a: ({ children, href }) => (
    <a
      href={href}
      target={href?.startsWith('http') ? '_blank' : undefined}
      rel={href?.startsWith('http') ? 'noreferrer' : undefined}
      className={answerPresentation.link}
    >
      {children}
    </a>
  ),
  strong: ({ children }) => <strong className="font-semibold text-zinc-950">{children}</strong>,
  code: ({ children, className }) => (
    <code className={className || answerPresentation.inlineCode}>{children}</code>
  ),
  pre: ({ children }) => <pre className={answerPresentation.codeBlock}>{children}</pre>,
  hr: () => <hr className={answerPresentation.thematicBreak} />,
  blockquote: ({ children }) => (
    <blockquote className={answerPresentation.blockquote}>{children}</blockquote>
  ),
  ol: ({ children, start }) => (
    <ol start={start} className={`${answerPresentation.list} list-decimal`}>
      {children}
    </ol>
  ),
  ul: ({ children }) => <ul className={`${answerPresentation.list} list-disc`}>{children}</ul>,
  li: ({ children }) => <li className={answerPresentation.listItem}>{children}</li>,
  table: ({ children }) => (
    <div className={answerPresentation.tableViewport}>
      <table className={answerPresentation.table}>{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="[&_tr]:border-zinc-300">{children}</thead>,
  tr: ({ children }) => <tr className={answerPresentation.tableBodyRow}>{children}</tr>,
  th: ({ children, style }) => (
    <th className={answerPresentation.tableHeadCell} style={style}>
      {children}
    </th>
  ),
  td: ({ children, style }) => (
    <td className={answerPresentation.tableBodyCell} style={style}>
      {children}
    </td>
  ),
}

const MarkdownChunk = memo(({ markdown }: { markdown: string }) => (
  <ReactMarkdown remarkPlugins={MARKDOWN_PLUGINS} components={MARKDOWN_COMPONENTS} skipHtml>
    {markdown}
  </ReactMarkdown>
))

MarkdownChunk.displayName = 'MarkdownChunk'

const listKind = (markdown: string): 'ordered' | 'unordered' | null => {
  const firstLine = markdown.trimStart().split('\n', 1)[0] ?? ''
  if (/^\d+[.)]\s/.test(firstLine)) return 'ordered'
  if (/^[-+*]\s/.test(firstLine)) return 'unordered'
  return null
}

const appendBlock = (blocks: string[], block: string): void => {
  const normalized = block.trim()
  if (!normalized) return
  const previous = blocks.at(-1)
  const kind = listKind(normalized)
  if (previous && kind !== null && listKind(previous) === kind) {
    blocks[blocks.length - 1] = `${previous}\n\n${normalized}`
    return
  }
  blocks.push(normalized)
}

const nextFenceState = (line: string, current: '`' | '~' | null): '`' | '~' | null => {
  const marker = /^(?<fence>`{3,}|~{3,})/.exec(line.trimStart())?.groups?.fence?.[0]
  if (marker !== '`' && marker !== '~') return current
  if (current === null) return marker
  return current === marker ? null : current
}

const markdownChunkHash = (markdown: string): string => {
  let hash = 2166136261
  for (let index = 0; index < markdown.length; index += 1) {
    hash ^= markdown.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return (hash >>> 0).toString(36)
}

/**
 * Split only at completed top-level Markdown blocks. Fenced code and loose
 * lists remain intact. Stable blocks are memoized, so provider deltas only
 * reparse the unfinished tail instead of the full answer accumulated so far.
 */
export const splitStreamingMarkdown = (
  markdown: string
): { completed: string[]; pending: string | null } => {
  const completed: string[] = []
  let pending = ''
  let fence: '`' | '~' | null = null

  for (const line of markdown.split('\n')) {
    fence = nextFenceState(line, fence)

    if (line.trim() === '' && fence === null) {
      appendBlock(completed, pending)
      pending = ''
      continue
    }
    pending = pending ? `${pending}\n${line}` : line
  }

  const streamEndsAtBoundary = /\n\s*\n$/.test(markdown) && fence === null
  if (streamEndsAtBoundary) {
    appendBlock(completed, pending)
    pending = ''
  }
  return { completed, pending: pending.trim() || null }
}

export const StreamingAnswerPreview = memo(({ markdown }: { markdown: string }) => {
  // Markdown parsing is intentionally deferred: when provider deltas arrive
  // faster than React can paint, intermediate tails may be skipped while the
  // input, scroll position, and activity timeline stay responsive.
  const deferredMarkdown = useDeferredValue(markdown)
  const chunks = useMemo(() => splitStreamingMarkdown(deferredMarkdown), [deferredMarkdown])
  const shouldReduceMotion = useReducedMotion()
  const occurrences = new Map<string, number>()

  return (
    <motion.article
      initial={shouldReduceMotion ? false : { opacity: 0, y: 2 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: shouldReduceMotion ? 0 : 0.18, ease: [0.22, 1, 0.36, 1] }}
      className={answerPresentation.article}
      data-answer-preview
      data-preview-render-pending={deferredMarkdown !== markdown ? 'true' : undefined}
      aria-busy="true"
    >
      {chunks.completed.map((chunk) => {
        const hash = markdownChunkHash(chunk)
        const occurrence = occurrences.get(hash) ?? 0
        occurrences.set(hash, occurrence + 1)
        return <MarkdownChunk key={`${hash}-${occurrence}`} markdown={chunk} />
      })}
      {chunks.pending ? <MarkdownChunk markdown={chunks.pending} /> : null}
    </motion.article>
  )
})

StreamingAnswerPreview.displayName = 'StreamingAnswerPreview'
