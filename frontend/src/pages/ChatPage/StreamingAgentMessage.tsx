import { VestryDataTable } from '@/components/ui/VestryDataTable'
import {
  LiveEvidenceInline,
  prepareEvidencePreview,
} from '@/components/widgets/AttributedAnswerRenderer'
import {
  LIVE_EVIDENCE_MARKER,
  type ParsedMarkdownBlock,
  type ParsedStreamingMarkdown,
  remarkParsedAnswer,
  splitStreamingMarkdown,
} from '@/components/widgets/answerMarkdown'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import {
  createLiveEvidenceIndex,
  resolveLiveEvidenceReferences,
} from '@/components/widgets/liveEvidenceReferences'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import type { Element } from 'hast'
import {
  Children,
  type ReactNode,
  createContext,
  memo,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import ReactMarkdown, { type Components, defaultUrlTransform } from 'react-markdown'
import rehypeKatex from 'rehype-katex'

type MarkdownAstNode = {
  type: string
  value?: string
  url?: string
  title?: string | null
  children?: MarkdownAstNode[]
}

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
        if ((kind === 'fact' || kind === 'value' || kind === 'cite') && references) {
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

const NO_APPEND = Number.POSITIVE_INFINITY
const MarkdownAnimationContext = createContext<{ live: boolean; words: Set<string> | null }>({
  live: false,
  words: null,
})
const MarkdownAppendFromContext = createContext(NO_APPEND)
const MarkdownChunkKeyContext = createContext('0')
const LiveEvidenceContext = createContext<ReadonlyMap<string, MaterializedToolEvidence>>(new Map())

const WORD_SEGMENTER =
  typeof Intl.Segmenter === 'function'
    ? new Intl.Segmenter(undefined, { granularity: 'word' })
    : null

const SEGMENT_CACHE_LIMIT = 500
const SEGMENT_CACHE_MAX_TEXT_LENGTH = 4096
const textSegmentsCache = new Map<string, readonly string[]>()
const EMPTY_LIVE_EVIDENCE: MaterializedToolEvidence[] = []

const splitTextSegments = (text: string): readonly string[] => {
  if (!text) return []
  const cacheable = text.length <= SEGMENT_CACHE_MAX_TEXT_LENGTH
  const cached = cacheable ? textSegmentsCache.get(text) : undefined
  if (cached) return cached
  const segments = WORD_SEGMENTER
    ? Array.from(WORD_SEGMENTER.segment(text), ({ segment }) => segment)
    : (text.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]+/gu) ?? [text])
  if (cacheable) {
    textSegmentsCache.set(text, segments)
    if (textSegmentsCache.size > SEGMENT_CACHE_LIMIT) {
      const oldest = textSegmentsCache.keys().next().value
      if (oldest !== undefined) textSegmentsCache.delete(oldest)
    }
  }
  return segments
}

const WORD_FADE_CLASS = 'vestry-markdown-fade-in'

function wordSegment(id: string, content: ReactNode, fresh: boolean, revealed: Set<string> | null) {
  // Only newly appended words install a ref. Settling is a paint change on
  // that DOM node and does not schedule a React update for the paragraph.
  const enter = fresh && revealed && !revealed.has(id)
    ? (node: HTMLSpanElement | null) => {
        if (node && !revealed.has(id)) {
          revealed.add(id)
          node.classList.add(WORD_FADE_CLASS)
        }
      }
    : undefined
  return <span key={id} ref={enter} data-markdown-segment={id}>{content}</span>
}

function textFragments(text: string, offset: number, unchanged: number) {
  const split = Math.max(0, Math.min(unchanged - offset, text.length))
  const parts: { offset: number; text: string; fresh: boolean }[] = []
  let start = offset
  for (const [portion, fresh] of [
    [text.slice(0, split), false],
    [text.slice(split), true],
  ] as const) {
    for (const segment of splitTextSegments(portion)) {
      parts.push({ offset: start, text: segment, fresh })
      start += segment.length
    }
  }
  return parts
}

function AnimatedText({
  text,
  id,
  sourceStart,
  sourceEnd,
}: {
  text: string
  id: string
  sourceStart: number
  sourceEnd: number
}) {
  const { live, words } = useContext(MarkdownAnimationContext)
  const appendFrom = useContext(MarkdownAppendFromContext)
  const unchanged = appendFrom >= sourceEnd ? text.length : Math.max(0, appendFrom - sourceStart)
  const committed = useRef<{ text: string; prefix: string; parts: ReturnType<typeof textFragments> } | null>(null)
  let display = committed.current
  if (!display || display.text !== text) {
    // Preserve the selected text node even when only half a word has arrived.
    const append = words && display && text.startsWith(display.text) ? display : null
    display = {
      text,
      prefix: append?.prefix ?? (live ? '' : text),
      parts: append
        ? [...append.parts, ...textFragments(text.slice(append.text.length), append.text.length, unchanged)]
        : live ? textFragments(text, 0, unchanged) : [],
    }
  }
  useLayoutEffect(() => { committed.current = display }, [display])
  return <>{display.prefix || null}{display.parts.map(part => wordSegment(`${id}:${part.offset}`, part.text, part.fresh, words))}</>
}

const AnimatedChildren = memo(
  ({
    children,
    node,
  }: {
    children: ReactNode
    node?: Element
  }) => {
    const chunkKey = useContext(MarkdownChunkKeyContext)
    return (
      <>
        {Children.map(children, (child, childIndex) => {
          if (typeof child !== 'string') return child
          const position = node?.children[childIndex]?.position ?? node?.position
          const start = position?.start.offset ?? 0
          return (
            <AnimatedText
              text={child}
              id={`${chunkKey}:${markdownNodeKey(node?.tagName ?? 'text', node)}:${childIndex}`}
              sourceStart={start}
              sourceEnd={position?.end.offset ?? start + child.length}
            />
          )
        })}
      </>
    )
  }
)

const markdownNodeKey = (
  type: string,
  node: { position?: { start?: { offset?: number } } } | undefined
): string => `${type}:${node?.position?.start?.offset ?? 0}`

const MARKDOWN_COMPONENTS: Components = {
  p: ({ children, node }) => (
    <p className={answerPresentation.paragraph}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </p>
  ),
  h1: ({ children, node }) => (
    <h1 className={answerPresentation.heading1}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h1>
  ),
  h2: ({ children, node }) => (
    <h2 className={answerPresentation.heading2}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h2>
  ),
  h3: ({ children, node }) => (
    <h3 className={answerPresentation.heading3}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h3>
  ),
  h4: ({ children, node }) => (
    <h4 className={answerPresentation.heading4}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h4>
  ),
  h5: ({ children, node }) => (
    <h5 className={answerPresentation.heading4}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h5>
  ),
  h6: ({ children, node }) => (
    <h6 className={answerPresentation.heading4}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </h6>
  ),
  a: ({ children, href, node }) => {
    const liveEvidence = useContext(LiveEvidenceContext)
    const chunkKey = useContext(MarkdownChunkKeyContext)
    const appendFrom = useContext(MarkdownAppendFromContext)
    const { words } = useContext(MarkdownAnimationContext)
    if (href?.toLowerCase().startsWith('value:')) {
      const references = resolveLiveEvidenceReferences(href.slice(6), liveEvidence)
      const text = Children.toArray(children).join('')
      return <LiveEvidenceInline kind="value" text={text} references={references} />
    }
    if (href?.startsWith(LIVE_EVIDENCE_PROTOCOL)) {
      const marker = href.slice(LIVE_EVIDENCE_PROTOCOL.length)
      const separator = marker.indexOf(':')
      const kind = marker.slice(0, separator)
      const rawReferences = marker.slice(separator + 1)
      const references = resolveLiveEvidenceReferences(rawReferences ?? '', liveEvidence)
      if ((kind === 'fact' || kind === 'value' || kind === 'cite') && references.length > 0) {
        return wordSegment(
          `${chunkKey}:${markdownNodeKey(`evidence-${kind}`, node)}`,
          <LiveEvidenceInline kind={kind} references={references} />,
          (node?.position?.start.offset ?? 0) >= appendFrom,
          words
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
        <AnimatedChildren node={node}>{children}</AnimatedChildren>
      </a>
    )
  },
  strong: ({ children, node }) => (
    <strong className="font-semibold text-foreground">
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </strong>
  ),
  em: ({ children, node }) => (
    <em>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </em>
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
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </li>
  ),
  table: ({ children }) => (
    <div className={answerPresentation.tableViewport}>
      <VestryDataTable stickyChatHeader className={answerPresentation.table}>
        {children}
      </VestryDataTable>
    </div>
  ),
  thead: ({ children }) => <thead>{children}</thead>,
  tr: ({ children }) => <tr>{children}</tr>,
  th: ({ children, style, node }) => (
    <th className={answerPresentation.tableHeadCell} style={style}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </th>
  ),
  td: ({ children, style, node }) => (
    <td className={answerPresentation.tableBodyCell} style={style}>
      <AnimatedChildren node={node}>{children}</AnimatedChildren>
    </td>
  ),
}

const MarkdownChunk = memo(
  ({
    block,
    chunkKey,
    appendFrom,
  }: {
    block: ParsedMarkdownBlock
    chunkKey: string
    appendFrom: number
  }) => (
    <MarkdownChunkKeyContext.Provider value={chunkKey}>
      <MarkdownAppendFromContext.Provider value={appendFrom}>
        <ReactMarkdown
          remarkPlugins={[[remarkParsedAnswer, block.tree], remarkLiveEvidence]}
          rehypePlugins={[rehypeKatex]}
          components={MARKDOWN_COMPONENTS}
          skipHtml
          urlTransform={(url) =>
            url.startsWith(LIVE_EVIDENCE_PROTOCOL) || url.toLowerCase().startsWith('value:')
              ? url
              : defaultUrlTransform(url)
          }
        >
          {block.markdown}
        </ReactMarkdown>
      </MarkdownAppendFromContext.Provider>
    </MarkdownChunkKeyContext.Provider>
  ),
  (previous, next) =>
    previous.block === next.block &&
    previous.chunkKey === next.chunkKey &&
    previous.appendFrom === next.appendFrom
)

MarkdownChunk.displayName = 'MarkdownChunk'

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
const useSmoothStreamingText = (target: string, enabled: boolean): string => {
  const committed = useRef({ shown: target, target })
  const [step, setStep] = useState<{ from: string; to: string } | null>(null)
  const from = committed.current.shown
  const next = step?.from === from && target.startsWith(step.to) ? step.to : from
  // The transcript can batch several provider deltas into one update. If the
  // batch fits in one frame, display it now. A queued burst keeps its cadence.
  const smallAppend = from === committed.current.target
    && target.length - from.length <= STREAM_REVEAL_MAX_CHARS
  const shown = enabled && !smallAppend && target.startsWith(from) ? next : target
  const hasBacklog = enabled && shown !== target

  useLayoutEffect(() => {
    committed.current = { shown, target }
  }, [shown, target])

  useEffect(() => {
    if (!hasBacklog) return
    // Keep the scheduled frame when several deltas arrive before it. A
    // correction or a disabled reveal has already painted the new text.
    const timer = window.setTimeout(() => {
      const latest = committed.current
      if (latest.shown !== shown || !latest.target.startsWith(shown)) return
      const count = Math.min(
        STREAM_REVEAL_MAX_CHARS,
        Math.max(STREAM_REVEAL_MIN_CHARS, Math.ceil((latest.target.length - shown.length) / STREAM_REVEAL_TARGET_FRAMES))
      )
      setStep({ from: shown, to: latest.target.slice(0, shown.length + count) })
    }, STREAM_REVEAL_FRAME_MS)
    return () => window.clearTimeout(timer)
  }, [hasBacklog, shown])

  return shown
}

export { splitStreamingMarkdown } from '@/components/widgets/answerMarkdown'

export const StreamingAgentMessage = memo(
  ({
    markdown,
    isStreaming = true,
    paceBursts = true,
    liveEvidence = EMPTY_LIVE_EVIDENCE,
  }: {
    markdown: string
    isStreaming?: boolean
    paceBursts?: boolean
    liveEvidence?: MaterializedToolEvidence[]
  }) => {
    const reducedMotion = usePrefersReducedMotion()
    const live = isStreaming && !reducedMotion
    const revealed = useSmoothStreamingText(markdown, live && paceBursts)
    const preview = useMemo(() => prepareEvidencePreview(revealed), [revealed])
    const committedFrame = useRef({ text: preview, appendFrom: NO_APPEND })
    const previous = committedFrame.current
    const frame = preview === previous.text ? previous : {
      text: preview,
      appendFrom: live && preview.startsWith(previous.text) ? previous.text.length : NO_APPEND,
    }
    useLayoutEffect(() => { committedFrame.current = frame }, [frame])
    const articleRef = useRef<HTMLElement>(null)
    const [revealedWords] = useState(() => new Set<string>())
    const animate = live && frame.appendFrom !== NO_APPEND
    const wordAnimation = useMemo(() => ({ live, words: animate ? revealedWords : null }), [live, animate, revealedWords])
    useLayoutEffect(() => {
      if (!animate && revealedWords.size) {
        articleRef.current?.querySelectorAll(`.${WORD_FADE_CLASS}`).forEach(node => node.classList.remove(WORD_FADE_CLASS))
      }
    }, [animate, revealedWords])
    const priorParse = useRef<ParsedStreamingMarkdown>(undefined)
    const parsed = useMemo(
      () => splitStreamingMarkdown(preview, isStreaming ? priorParse.current : undefined),
      [preview, isStreaming]
    )
    useLayoutEffect(() => {
      priorParse.current = isStreaming ? parsed : undefined
    }, [parsed, isStreaming])
    const chunks = parsed.pending ? [...parsed.completed, parsed.pending] : parsed.completed
    const evidenceByReference = useMemo(() => createLiveEvidenceIndex(liveEvidence), [liveEvidence])
    const content = (
      <MarkdownAnimationContext.Provider value={wordAnimation}>
        <LiveEvidenceContext.Provider value={evidenceByReference}>
          {chunks.map((block) => (
            <MarkdownChunk
              key={block.start}
              chunkKey={`stream-block-${block.start}`}
              block={block}
              appendFrom={
                frame.appendFrom >= block.start + block.markdown.length
                  ? NO_APPEND
                  : Math.max(0, frame.appendFrom - block.start)
              }
            />
          ))}
        </LiveEvidenceContext.Provider>
      </MarkdownAnimationContext.Provider>
    )
    return (
      <article
        ref={articleRef}
        className={answerPresentation.article}
        onAnimationEnd={(event) => {
          if (event.target instanceof HTMLElement && event.target.hasAttribute('data-markdown-segment'))
            event.target.classList.remove(WORD_FADE_CLASS)
        }}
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
