import {
  LiveEvidenceInline,
  prepareEvidencePreview,
} from '@/components/widgets/AttributedAnswerRenderer'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import {
  Children,
  type ReactNode,
  createContext,
  memo,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import ReactMarkdown, { type Components, defaultUrlTransform } from 'react-markdown'
import remarkGfm from 'remark-gfm'

type MarkdownAstNode = {
  type: string
  value?: string
  url?: string
  title?: string | null
  children?: MarkdownAstNode[]
}

const LIVE_EVIDENCE_MARKER = /\[(value|cite):([^\]\n]+)\]/gi
const LIVE_EVIDENCE_PROTOCOL = 'vestry-evidence:'

const remarkLiveEvidence = () => (tree: MarkdownAstNode) => {
  const visit = (node: MarkdownAstNode): void => {
    if (!node.children || node.type === 'link' || node.type === 'code') return
    const nextChildren: MarkdownAstNode[] = []
    for (const child of node.children) {
      if (child.type !== 'text' || typeof child.value !== 'string') {
        visit(child)
        nextChildren.push(child)
        continue
      }
      let cursor = 0
      for (const match of child.value.matchAll(LIVE_EVIDENCE_MARKER)) {
        const start = match.index ?? 0
        if (start > cursor) {
          nextChildren.push({ type: 'text', value: child.value.slice(cursor, start) })
        }
        const kind = match[1]?.toLowerCase()
        const references = match[2]
          ?.split(',')
          .map((reference) => reference.trim())
          .filter(Boolean)
          .join(',')
        if ((kind === 'value' || kind === 'cite') && references) {
          nextChildren.push({
            type: 'link',
            url: `${LIVE_EVIDENCE_PROTOCOL}${kind}:${references}`,
            title: null,
            children: [{ type: 'text', value: match[0] }],
          })
        }
        cursor = start + match[0].length
      }
      if (cursor === 0) {
        nextChildren.push(child)
      } else if (cursor < child.value.length) {
        nextChildren.push({ type: 'text', value: child.value.slice(cursor) })
      }
    }
    node.children = nextChildren
  }
  visit(tree)
}

const MARKDOWN_PLUGINS = [remarkGfm, remarkLiveEvidence]

type MarkdownAnimationState = {
  active: boolean
  settledKeys: Set<string>
}

const MarkdownAnimationContext = createContext<MarkdownAnimationState>({
  active: false,
  settledKeys: new Set(),
})
const MarkdownChunkKeyContext = createContext('0')
const LiveEvidenceContext = createContext<ReadonlyMap<string, MaterializedToolEvidence>>(new Map())

const WORD_SEGMENTER =
  typeof Intl.Segmenter === 'function'
    ? new Intl.Segmenter(undefined, { granularity: 'word' })
    : null

const splitTextSegments = (text: string): string[] => {
  if (!text) return []
  if (WORD_SEGMENTER) {
    return Array.from(WORD_SEGMENTER.segment(text), ({ segment }) => segment)
  }
  return text.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]+/gu) ?? [text]
}

const FadeSegment = ({ segmentId, children }: { segmentId: string; children: ReactNode }) => {
  const animation = useContext(MarkdownAnimationContext)
  const [settled, setSettled] = useState(
    () => !animation.active || animation.settledKeys.has(segmentId)
  )

  useEffect(() => {
    if (!animation.active && !settled) {
      animation.settledKeys.add(segmentId)
      setSettled(true)
    }
  }, [animation, segmentId, settled])

  return (
    <span
      className={animation.active && !settled ? 'vestry-markdown-fade-in' : undefined}
      data-markdown-segment={segmentId}
      onAnimationEnd={() => {
        animation.settledKeys.add(segmentId)
        setSettled(true)
      }}
    >
      {children}
    </span>
  )
}

const AnimatedChildren = ({
  children,
  nodeKey,
}: {
  children: ReactNode
  nodeKey: string
}) => {
  const chunkKey = useContext(MarkdownChunkKeyContext)
  return (
    <>
      {Children.map(children, (child, childIndex) => {
        if (typeof child !== 'string') return child
        return splitTextSegments(child).map((segment, segmentIndex) => {
          const segmentId = `${chunkKey}:${nodeKey}:${childIndex}:${segmentIndex}`
          return (
            <FadeSegment key={segmentId} segmentId={segmentId}>
              {segment}
            </FadeSegment>
          )
        })
      })}
    </>
  )
}

const markdownNodeKey = (
  type: string,
  node: { position?: { start?: { offset?: number } } } | undefined
): string => `${type}:${node?.position?.start?.offset ?? 0}`

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children, node }) => (
    <p className={answerPresentation.paragraph}>
      <AnimatedChildren nodeKey={markdownNodeKey('p', node)}>{children}</AnimatedChildren>
    </p>
  ),
  h1: ({ children, node }) => (
    <h1 className={answerPresentation.heading1}>
      <AnimatedChildren nodeKey={markdownNodeKey('h1', node)}>{children}</AnimatedChildren>
    </h1>
  ),
  h2: ({ children, node }) => (
    <h2 className={answerPresentation.heading2}>
      <AnimatedChildren nodeKey={markdownNodeKey('h2', node)}>{children}</AnimatedChildren>
    </h2>
  ),
  h3: ({ children, node }) => (
    <h3 className={answerPresentation.heading3}>
      <AnimatedChildren nodeKey={markdownNodeKey('h3', node)}>{children}</AnimatedChildren>
    </h3>
  ),
  h4: ({ children, node }) => (
    <h4 className={answerPresentation.heading4}>
      <AnimatedChildren nodeKey={markdownNodeKey('h4', node)}>{children}</AnimatedChildren>
    </h4>
  ),
  a: ({ children, href, node }) => {
    const liveEvidence = useContext(LiveEvidenceContext)
    const chunkKey = useContext(MarkdownChunkKeyContext)
    if (href?.toLowerCase().startsWith('value:')) {
      const reference = liveEvidence.get(href.slice(6))
      const text = Children.toArray(children).join('')
      return (
        <LiveEvidenceInline kind="value" text={text} references={reference ? [reference] : []} />
      )
    }
    if (href?.startsWith(LIVE_EVIDENCE_PROTOCOL)) {
      const [kind, rawReferences] = href.slice(LIVE_EVIDENCE_PROTOCOL.length).split(':', 2)
      const references = (rawReferences ?? '').split(',').flatMap((reference) => {
        const evidence = liveEvidence.get(reference)
        return evidence ? [evidence] : []
      })
      if ((kind === 'value' || kind === 'cite') && references.length > 0) {
        return (
          <FadeSegment segmentId={`${chunkKey}:${markdownNodeKey(`evidence-${kind}`, node)}`}>
            <LiveEvidenceInline kind="cite" references={references} />
          </FadeSegment>
        )
      }
      return null
    }
    return (
      <a
        href={href}
        target={href?.startsWith('http') ? '_blank' : undefined}
        rel={href?.startsWith('http') ? 'noreferrer' : undefined}
        className={answerPresentation.link}
      >
        <AnimatedChildren nodeKey={markdownNodeKey('a', node)}>{children}</AnimatedChildren>
      </a>
    )
  },
  strong: ({ children, node }) => (
    <strong className="font-semibold text-foreground">
      <AnimatedChildren nodeKey={markdownNodeKey('strong', node)}>{children}</AnimatedChildren>
    </strong>
  ),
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
  li: ({ children, node }) => (
    <li className={answerPresentation.listItem}>
      <AnimatedChildren nodeKey={markdownNodeKey('li', node)}>{children}</AnimatedChildren>
    </li>
  ),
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

const MarkdownChunk = memo(({ markdown, chunkKey }: { markdown: string; chunkKey: string }) => (
  <MarkdownChunkKeyContext.Provider value={chunkKey}>
    <ReactMarkdown
      remarkPlugins={MARKDOWN_PLUGINS}
      components={MARKDOWN_COMPONENTS}
      skipHtml
      urlTransform={(url) =>
        url.startsWith(LIVE_EVIDENCE_PROTOCOL) || url.toLowerCase().startsWith('value:')
          ? url
          : defaultUrlTransform(url)
      }
    >
      {prepareEvidencePreview(markdown)}
    </ReactMarkdown>
  </MarkdownChunkKeyContext.Provider>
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

const STREAM_REVEAL_FRAME_MS = 16
const STREAM_REVEAL_MIN_CHARS = 12
const STREAM_REVEAL_MAX_CHARS = 48
const STREAM_REVEAL_TARGET_FRAMES = 45

/**
 * Provider streams are not guaranteed to arrive at human-readable cadence.
 * In particular, Responses-compatible adapters may flush the full answer as
 * hundreds of deltas in a few hundred milliseconds. Preserve the exact target
 * text while draining append-only bursts over animation-sized frames.
 */
const useSmoothStreamingText = (
  target: string,
  enabled = true
): { markdown: string; isComplete: boolean } => {
  const [markdown, setMarkdown] = useState(target)

  useEffect(() => {
    if (!enabled) {
      setMarkdown(target)
      return undefined
    }
    if (markdown === target) return undefined
    if (!target.startsWith(markdown)) {
      // Retractions and canonical rewrites are not stream deltas. Applying
      // those atomically avoids revealing text that is no longer authoritative.
      setMarkdown(target)
      return undefined
    }

    const remaining = target.length - markdown.length
    const step = Math.min(
      STREAM_REVEAL_MAX_CHARS,
      Math.max(STREAM_REVEAL_MIN_CHARS, Math.ceil(remaining / STREAM_REVEAL_TARGET_FRAMES))
    )
    const timer = window.setTimeout(() => {
      setMarkdown((current) =>
        target.startsWith(current)
          ? target.slice(0, Math.min(target.length, current.length + step))
          : target
      )
    }, STREAM_REVEAL_FRAME_MS)

    return () => window.clearTimeout(timer)
  }, [enabled, markdown, target])

  return { markdown, isComplete: markdown === target }
}

const nextFenceState = (line: string, current: '`' | '~' | null): '`' | '~' | null => {
  const marker = /^(?<fence>`{3,}|~{3,})/.exec(line.trimStart())?.groups?.fence?.[0]
  if (marker !== '`' && marker !== '~') return current
  if (current === null) return marker
  return current === marker ? null : current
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

export const StreamingAgentMessage = memo(
  ({
    markdown,
    isStreaming = true,
    liveEvidence = [],
  }: {
    markdown: string
    isStreaming?: boolean
    liveEvidence?: MaterializedToolEvidence[]
  }) => {
    const revealed = useSmoothStreamingText(markdown, isStreaming)
    const chunks = useMemo(() => splitStreamingMarkdown(revealed.markdown), [revealed.markdown])
    const settledKeys = useRef(new Set<string>())
    const animation = useMemo(
      () => ({ active: isStreaming, settledKeys: settledKeys.current }),
      [isStreaming]
    )
    const evidenceByReference = useMemo(
      () => new Map(liveEvidence.map((entry) => [entry.model_ref, entry])),
      [liveEvidence]
    )
    const content = (
      <MarkdownAnimationContext.Provider value={animation}>
        <LiveEvidenceContext.Provider value={evidenceByReference}>
          {chunks.completed.map((chunk, index) => (
            <MarkdownChunk
              key={`stream-block-${index}`}
              chunkKey={`stream-block-${index}`}
              markdown={chunk}
            />
          ))}
          {chunks.pending ? (
            <MarkdownChunk
              key={`stream-block-${chunks.completed.length}`}
              chunkKey={`stream-block-${chunks.completed.length}`}
              markdown={chunks.pending}
            />
          ) : null}
        </LiveEvidenceContext.Provider>
      </MarkdownAnimationContext.Provider>
    )
    return (
      <article
        className={answerPresentation.article}
        data-agent-message
        data-streaming-agent-message={isStreaming ? 'true' : undefined}
        aria-busy={isStreaming}
      >
        {content}
      </article>
    )
  }
)

StreamingAgentMessage.displayName = 'StreamingAgentMessage'
