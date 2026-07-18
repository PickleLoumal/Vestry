import 'katex/dist/katex.min.css'

import { type ReactNode, cloneElement, isValidElement, useMemo } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'

import type { AnalysisPart, ArtifactPayload, FactRow, VerifiedClaim } from '@/shared/api/streaming'

import { type FactHoverTone, FactSpan } from './FactSpan'
import { DREAM_PROFILE_PATH, linkifyDreamProfileRevisionIds } from './dreamProfileRevisionLink'
import { normalizeCurrencyMarkdown } from './markdownNormalization'

interface StructuredDocumentRendererProps {
  parts?: AnalysisPart[] | null
  facts?: FactRow[]
  artifacts?: ArtifactPayload[]
  renderProposalRef?: (groupId: string) => ReactNode
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
  factHoverScale?: number
  factHoverTone?: FactHoverTone
  pinnedFactId?: string | null
}

interface FactRenderContext {
  factLookup: Map<string, FactRow>
  claimLookup: Map<string, VerifiedClaim>
  onFactSelect?: (factId: string) => void
  selectedFactId?: string | null
  factHoverScale?: number
  factHoverTone?: FactHoverTone
  pinnedFactId?: string | null
}

const FACT_TOKEN_REGEX = /[\{｛]{2}\s*FACT\s*:\s*([^}｝]+?)\s*[\}｝]{2}/gi
const QUOTED_STRONG_REGEX = /\*\*([“"「『《‘'])([^*\n]+?)([”"」』》’'])\*\*/g
const OPENING_QUOTE_STRONG_REGEX = /\*\*([“"「『《‘'])([^*\n]+?)\*\*/g
const TRAILING_PUNCT_STRONG_REGEX = /([)\]}>）】》」』”’])\*\*(?=[A-Za-z0-9_\u3400-\u9FFF])/g

const normalizeQuotedStrongMarkdown = (markdown: string): string =>
  markdown
    .replace(QUOTED_STRONG_REGEX, '$1**$2**$3')
    .replace(OPENING_QUOTE_STRONG_REGEX, '$1**$2**')
    .replace(TRAILING_PUNCT_STRONG_REGEX, '**$1')

const containsFactToken = (value: string): boolean => {
  FACT_TOKEN_REGEX.lastIndex = 0
  return FACT_TOKEN_REGEX.test(value)
}

const extractTextContent = (node: ReactNode): string => {
  if (typeof node === 'string') return node
  if (typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractTextContent).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return extractTextContent(node.props.children)
  return ''
}

const containsFactNode = (node: ReactNode): boolean => {
  if (Array.isArray(node)) return node.some(containsFactNode)
  if (!isValidElement<{ children?: ReactNode }>(node)) return false
  if (node.type === FactSpan) return true
  return containsFactNode(node.props.children)
}

const responsiveTableClassName = 'w-full min-w-[42rem] table-fixed'
const responsiveTableHeaderCellClassName =
  'px-4 py-2.5 text-left align-top text-[12px] font-medium text-zinc-500 tracking-tight whitespace-normal break-words first:pl-0 last:pr-0'
const responsiveTableCellClassName =
  'px-4 py-2.5 align-top text-[13px] font-normal text-zinc-900 whitespace-normal break-words first:pl-0 last:pr-0'
const inlineArtifactTableBaseClassName = 'w-full table-auto border-collapse text-left'
const unorderedListClassName = 'my-4 list-outside list-disc space-y-2.5 pl-5'
const orderedListClassName = 'my-4 list-outside list-decimal space-y-2.5 pl-5'
const listItemClassName =
  'pl-1 text-[15px] font-normal text-zinc-900 leading-7 marker:font-normal marker:text-zinc-400 [&>ol]:mt-2 [&>p]:mb-2 [&>p:last-child]:mb-0 [&>ul]:mt-2'

/**
 * Resolved FACT cites often leak legacy `[`/`［`; models may omit closing `]` when punctuation follows (`[-9.3% ,`).
 * Strip one opening bracket glued to the token; swallow ASCII `]` or `］` immediately after the token when present.
 */
const normalizeCitationAdjacentToResolvedFactToken = ({
  chunkBeforeToken,
  textAfterFactTokenMatch,
}: {
  chunkBeforeToken: string
  textAfterFactTokenMatch: string
}): { trimmedBefore: string; swallowCloseBracketChars: number } => {
  const trimmedBefore = chunkBeforeToken.replace(/[\[\uFF3B]\s*$/, '')
  const closeMatch = textAfterFactTokenMatch.match(/^(\s*)([\]\uFF3D])/)
  const swallowCloseBracketChars = closeMatch?.[0].length ?? 0
  return { trimmedBefore, swallowCloseBracketChars }
}

const buildTokenizedMarkdown = (parts: AnalysisPart[] | null | undefined): string => {
  if (!parts?.length) {
    return ''
  }

  return parts
    .map((part) => {
      if (part.type === 'text') return part.text
      if (part.type === 'ref') return `{{FACT:${part.fact_id}}}`
      return ''
    })
    .join('')
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const formatCellValue = (value: unknown): string => {
  if (typeof value === 'string') return value
  if (typeof value === 'number') return Number.isFinite(value) ? value.toLocaleString() : '—'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  return '—'
}

const displayValueForColumn = (row: Record<string, unknown>, key: string): string =>
  formatCellValue(row[`${key}_display`] ?? row[key])

const artifactTableMinWidthClassName = (columns: Record<string, unknown>[]): string =>
  columns.length >= 8 ? 'min-w-[88rem]' : 'min-w-[42rem]'

const artifactColumnWidthClassName = (column: Record<string, unknown>): string => {
  const key = String(column.key ?? '')
  const valueType = String(column.value_type ?? '')

  if (key === 'verdict') return 'min-w-[24rem] whitespace-normal break-words'
  if (key === 'label') return 'min-w-[9rem] whitespace-nowrap'
  if (key === 'post_trip_liquid_assets') return 'min-w-[11rem] whitespace-nowrap'
  if (valueType === 'currency') return 'min-w-[9.5rem] whitespace-nowrap'
  if (valueType === 'percent') return 'min-w-[8rem] whitespace-nowrap'
  if (valueType === 'months') return 'min-w-[7rem] whitespace-nowrap'
  if (valueType === 'boolean') return 'min-w-[5rem] whitespace-nowrap'
  return 'min-w-[8rem] whitespace-normal break-words'
}

const InlineTableArtifact = ({ artifact }: { artifact: ArtifactPayload }) => {
  if (artifact.kind !== 'table' || !isRecord(artifact.data)) {
    return null
  }
  const rawColumns = artifact.data.columns
  const rawRows = artifact.data.rows
  const columns: Record<string, unknown>[] = Array.isArray(rawColumns)
    ? (rawColumns as unknown[]).filter(isRecord)
    : []
  const rows: Record<string, unknown>[] = Array.isArray(rawRows)
    ? (rawRows as unknown[]).filter(isRecord)
    : []
  if (columns.length === 0 || rows.length === 0) {
    return null
  }

  return (
    <div className="my-6 w-full overflow-hidden rounded-[18px] border border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      {artifact.title ? (
        <div className="border-b border-border/55 px-6 pb-4 pt-5 text-[13px] font-medium text-foreground">
          {artifact.title}
        </div>
      ) : null}
      <div className="w-full overflow-x-auto">
        <table
          className={`${inlineArtifactTableBaseClassName} ${artifactTableMinWidthClassName(columns)}`}
        >
          <thead>
            <tr className="border-b border-border/55 bg-muted/25">
              {columns.map((column) => {
                const key = String(column.key ?? '')
                return (
                  <th
                    key={key}
                    scope="col"
                    className={`${artifactColumnWidthClassName(column)} px-6 py-3 text-left align-top text-[11px] font-medium uppercase tracking-normal text-muted-foreground`}
                  >
                    {String(column.label ?? key)}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr
                key={String(row.scenario_id ?? rowIndex)}
                className="border-b border-border/45 last:border-0"
              >
                {columns.map((column) => {
                  const key = String(column.key ?? '')
                  const source = String(column.source ?? '')
                  return (
                    <td
                      key={key}
                      className={[
                        `${artifactColumnWidthClassName(column)} px-6 py-3.5 align-top text-[13px] leading-5 text-foreground`,
                        source === 'backend' ? 'tabular-nums' : '',
                      ].join(' ')}
                    >
                      {displayValueForColumn(row, key)}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

const renderFactString = (
  text: string,
  context: FactRenderContext,
  keyPrefix: string
): ReactNode => {
  FACT_TOKEN_REGEX.lastIndex = 0

  const matches = Array.from(text.matchAll(FACT_TOKEN_REGEX))
  if (matches.length === 0) {
    return text
  }

  const nodes: ReactNode[] = []
  let cursor = 0

  for (const [index, match] of matches.entries()) {
    const factId = match[1]?.trim()
    const tokenIndex = match.index ?? 0

    let advancePastToken = match[0].length
    let leadChunk = tokenIndex > cursor ? text.slice(cursor, tokenIndex) : ''
    let trailingAfterToken = text.slice(tokenIndex + match[0].length)

    if (factId) {
      const resolved = Boolean(context.factLookup.get(factId))
      if (resolved) {
        const { trimmedBefore, swallowCloseBracketChars } =
          normalizeCitationAdjacentToResolvedFactToken({
            chunkBeforeToken: cursor < tokenIndex ? text.slice(cursor, tokenIndex) : '',
            textAfterFactTokenMatch: trailingAfterToken,
          })
        if (cursor < tokenIndex) {
          leadChunk = trimmedBefore
        }
        advancePastToken += swallowCloseBracketChars
        trailingAfterToken = trailingAfterToken.slice(swallowCloseBracketChars)
      }
    }

    if (factId) {
      const fact = context.factLookup.get(factId)
      const renderFactNode = (className?: string): ReactNode =>
        fact ? (
          <FactSpan
            key={`${keyPrefix}-fact-${index}-${factId}`}
            fact={fact}
            verification={context.claimLookup.get(factId) ?? null}
            selected={context.selectedFactId === fact.id}
            onSelect={context.onFactSelect}
            className={className}
            hoverScale={context.factHoverScale}
            hoverTone={context.factHoverTone}
            pinned={context.pinnedFactId === factId}
          />
        ) : (
          <span
            key={`${keyPrefix}-missing-${index}-${factId}`}
            data-fact-id={factId}
            className={['text-zinc-400', className].filter(Boolean).join(' ')}
          >
            [{factId}]
          </span>
        )
      const strongCloseIndex = trailingAfterToken.indexOf('**')
      if (leadChunk.endsWith('**') && strongCloseIndex >= 0) {
        const beforeStrong = leadChunk.slice(0, -2)
        const strongTail = trailingAfterToken.slice(0, strongCloseIndex)
        if (beforeStrong.length > 0) {
          nodes.push(beforeStrong)
        }
        nodes.push(
          <strong
            key={`${keyPrefix}-strong-fact-${index}-${factId}`}
            className="font-semibold text-zinc-900"
          >
            {renderFactNode('font-semibold')}
            {strongTail}
          </strong>
        )
        advancePastToken += strongCloseIndex + 2
        cursor = tokenIndex + advancePastToken
        continue
      }

      if (leadChunk.length > 0) {
        nodes.push(leadChunk)
      }
      if (fact) {
        nodes.push(renderFactNode())
      } else {
        nodes.push(renderFactNode())
      }
    } else if (leadChunk.length > 0) {
      nodes.push(leadChunk)
    }

    cursor = tokenIndex + advancePastToken
  }

  if (cursor < text.length) {
    nodes.push(text.slice(cursor))
  }

  return nodes
}

const replaceFactTokens = (
  value: ReactNode,
  context: FactRenderContext,
  keyPrefix: string
): ReactNode => {
  if (typeof value === 'string') {
    return renderFactString(value, context, keyPrefix)
  }

  if (Array.isArray(value)) {
    return value.flatMap((child, index) =>
      replaceFactTokens(child, context, `${keyPrefix}-${index}`)
    )
  }

  if (isValidElement<{ children?: ReactNode }>(value)) {
    const currentChildren = value.props.children
    if (currentChildren === undefined) {
      return value
    }

    if (value.type === 'code' && containsFactToken(extractTextContent(currentChildren))) {
      return replaceFactTokens(currentChildren, context, `${keyPrefix}-code`)
    }

    return cloneElement(
      value,
      undefined,
      replaceFactTokens(currentChildren, context, `${keyPrefix}-child`)
    )
  }

  return value
}

export const StructuredDocumentRenderer = ({
  parts,
  facts = [],
  artifacts = [],
  renderProposalRef,
  verifiedClaims = [],
  selectedFactId,
  onFactSelect,
  factHoverScale,
  factHoverTone,
  pinnedFactId,
}: StructuredDocumentRendererProps) => {
  const contentBlocks = useMemo(() => {
    const blocks: Array<
      | { type: 'markdown'; key: string; document: string }
      | { type: 'artifact'; key: string; artifactId: string }
      | { type: 'proposal'; key: string; groupId: string }
    > = []
    let buffer: AnalysisPart[] = []
    const flush = () => {
      const document = buildTokenizedMarkdown(buffer)
      if (document.trim()) {
        blocks.push({
          type: 'markdown',
          key: `markdown-${blocks.length}`,
          document,
        })
      }
      buffer = []
    }
    for (const part of parts ?? []) {
      if (part.type === 'artifact_ref') {
        flush()
        blocks.push({
          type: 'artifact',
          key: `artifact-${part.artifact_id}-${blocks.length}`,
          artifactId: part.artifact_id,
        })
      } else if (part.type === 'proposal_ref') {
        flush()
        blocks.push({
          type: 'proposal',
          key: `proposal-${part.group_id}-${blocks.length}`,
          groupId: part.group_id,
        })
      } else {
        buffer.push(part)
      }
    }
    flush()
    return blocks
  }, [parts])
  const artifactLookup = useMemo(
    () => new Map(artifacts.map((artifact) => [artifact.artifact_id, artifact])),
    [artifacts]
  )
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])
  const claimLookup = useMemo(
    () => new Map(verifiedClaims.map((claim) => [claim.fact_id, claim])),
    [verifiedClaims]
  )

  if (contentBlocks.length === 0) {
    return null
  }

  const context: FactRenderContext = {
    factLookup,
    claimLookup,
    onFactSelect,
    selectedFactId,
    factHoverScale,
    factHoverTone,
    pinnedFactId,
  }

  const withFactTokens = (children: ReactNode, key: string): ReactNode =>
    replaceFactTokens(children, context, key)

  const renderMarkdown = (document: string, key: string) => (
    <ReactMarkdown
      key={key}
      remarkPlugins={[remarkMath, remarkGfm]}
      rehypePlugins={[rehypeKatex]}
      components={{
        p: ({ children }) => (
          <p className="mb-4 last:mb-0 text-[15px] font-normal text-zinc-900 leading-7">
            {withFactTokens(children, `${key}-p`)}
          </p>
        ),
        strong: ({ children }) => (
          <strong className="font-semibold text-zinc-900">
            {withFactTokens(children, `${key}-strong`)}
          </strong>
        ),
        em: ({ children }) => <em>{withFactTokens(children, `${key}-em`)}</em>,
        h1: ({ children }) => (
          <h1 className="mt-10 mb-6 text-[22px] font-medium text-zinc-900 tracking-tight first:mt-0">
            {withFactTokens(children, `${key}-h1`)}
          </h1>
        ),
        h2: ({ children }) => (
          <h2 className="mt-8 mb-4 text-[18px] font-medium text-zinc-900 tracking-tight first:mt-0">
            {withFactTokens(children, `${key}-h2`)}
          </h2>
        ),
        h3: ({ children }) => (
          <h3 className="mt-6 mb-3 text-[15px] font-medium text-zinc-900 tracking-tight first:mt-0">
            {withFactTokens(children, `${key}-h3`)}
          </h3>
        ),
        ul: ({ children }) => <ul className={unorderedListClassName}>{children}</ul>,
        ol: ({ children }) => <ol className={orderedListClassName}>{children}</ol>,
        li: ({ children }) => (
          <li className={listItemClassName}>{withFactTokens(children, `${key}-li`)}</li>
        ),
        blockquote: ({ children }) => (
          <blockquote className="my-6 border-l border-zinc-200 pl-4 text-zinc-700">
            {withFactTokens(children, `${key}-blockquote`)}
          </blockquote>
        ),
        hr: () => <div className="my-8 border-t border-zinc-100" />,
        a: ({ href, children }) =>
          href === DREAM_PROFILE_PATH ? (
            <a
              href={href}
              title="Open Dream profile"
              className="inline rounded-sm underline decoration-zinc-300 underline-offset-2 transition-colors hover:decoration-zinc-700 focus-visible:decoration-zinc-900"
            >
              {withFactTokens(children, `${key}-a`)}
            </a>
          ) : href ? (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-zinc-700 underline underline-offset-2 hover:text-zinc-900"
            >
              {withFactTokens(children, `${key}-a`)}
            </a>
          ) : (
            <>{withFactTokens(children, `${key}-a`)}</>
          ),
        code: ({ children, className }) => {
          const text = extractTextContent(children)
          const isCodeBlock = typeof className === 'string' && className.startsWith('language-')
          if (!isCodeBlock && (containsFactToken(text) || containsFactNode(children))) {
            return <>{withFactTokens(children, `${key}-code`)}</>
          }
          return (
            <code className="rounded-sm bg-zinc-100 px-1 py-0.5 font-mono text-[12px] text-zinc-900">
              {children}
            </code>
          )
        },
        table: ({ children }) => (
          <div className="my-6 w-full max-w-full overflow-x-auto">
            <table className={responsiveTableClassName}>{children}</table>
          </div>
        ),
        thead: ({ children }) => <thead className="border-b border-zinc-200">{children}</thead>,
        tbody: ({ children }) => <tbody>{children}</tbody>,
        tr: ({ children }) => (
          <tr className="border-b border-zinc-100 last:border-b-0">{children}</tr>
        ),
        th: ({ children }) => (
          <th className={responsiveTableHeaderCellClassName}>
            {withFactTokens(children, `${key}-th`)}
          </th>
        ),
        td: ({ children }) => (
          <td className={responsiveTableCellClassName}>{withFactTokens(children, `${key}-td`)}</td>
        ),
      }}
    >
      {linkifyDreamProfileRevisionIds(
        normalizeQuotedStrongMarkdown(normalizeCurrencyMarkdown(document))
      )}
    </ReactMarkdown>
  )

  return (
    <div className="w-full">
      <div className="max-w-none text-[15px] font-normal text-zinc-900 leading-7">
        {contentBlocks.map((block) => {
          if (block.type === 'markdown') {
            return renderMarkdown(block.document, block.key)
          }
          if (block.type === 'proposal') {
            return (
              <div key={block.key} className="my-4" data-proposal-ref={block.groupId}>
                {renderProposalRef?.(block.groupId)}
              </div>
            )
          }
          const artifact = artifactLookup.get(block.artifactId)
          return artifact ? <InlineTableArtifact key={block.key} artifact={artifact} /> : null
        })}
      </div>
    </div>
  )
}
