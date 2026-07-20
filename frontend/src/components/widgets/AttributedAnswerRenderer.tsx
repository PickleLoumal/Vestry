import katex from 'katex'
import 'katex/dist/katex.min.css'
import { type ReactNode, useMemo } from 'react'

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import {
  type AnswerBlock,
  type AnswerDocument,
  type AttributedAnswer,
  type AttributionGraphSnapshot,
  type ClaimAssessment,
  type EvidenceItem,
  type InlineNode,
  ProtocolViolation,
  parseAttributedAnswer,
} from '@/shared/api/attribution'
import type { ArtifactPayload } from '@/shared/api/streaming'

type RenderContext = {
  attribution: AttributionGraphSnapshot
  evidenceById: Map<string, EvidenceItem>
  assessmentByClaimId: Map<string, ClaimAssessment>
  artifactsById: Map<string, ArtifactPayload>
  renderArtifactRef?: (artifact: ArtifactPayload) => ReactNode
  renderProposalRef?: (groupId: string) => ReactNode
  onEvidenceSelect?: (evidenceId: string) => void
}

export interface AttributedAnswerRendererProps {
  answer: unknown
  artifacts?: ArtifactPayload[]
  renderArtifactRef?: (artifact: ArtifactPayload) => ReactNode
  renderProposalRef?: (groupId: string) => ReactNode
  onEvidenceSelect?: (evidenceId: string) => void
  className?: string
}

const statusCopy: Record<ClaimAssessment['status'], string> = {
  verified_direct: 'Verified directly',
  verified_derived: 'Verified calculation',
  supported_external: 'Supported externally',
  unsupported: 'Unsupported',
  contradicted: 'Contradicted',
  unverifiable: 'Unverifiable',
  interpretive: 'Interpretive',
}

const statusTone: Record<ClaimAssessment['status'], string> = {
  verified_direct: 'bg-emerald-50 text-emerald-800 ring-emerald-200/70',
  verified_derived: 'bg-sky-50 text-sky-800 ring-sky-200/70',
  supported_external: 'bg-blue-50 text-blue-800 ring-blue-200/70',
  unsupported: 'bg-amber-50 text-amber-900 ring-amber-200/80',
  contradicted: 'bg-red-50 text-red-800 ring-red-200/80',
  unverifiable: 'bg-zinc-100 text-zinc-700 ring-zinc-200',
  interpretive: 'bg-violet-50 text-violet-800 ring-violet-200/70',
}

const sourceLabel = (source: EvidenceItem['source']): string =>
  ({
    quant: 'Quant',
    calc: 'Calculation',
    scout: 'Scout',
    ledger: 'Ledger',
    web: 'Web',
    user: 'User input',
  })[source]

const isSafeHref = (href: string): boolean =>
  href.startsWith('/') || href.startsWith('#') || /^(https?:|mailto:)/i.test(href)

const renderMath = (value: string, displayMode: boolean): string =>
  katex.renderToString(value, { displayMode, throwOnError: false, strict: 'warn' })

const MathMarkup = ({ value, displayMode }: { value: string; displayMode: boolean }) => {
  const html = useMemo(() => renderMath(value, displayMode), [displayMode, value])
  const Tag = displayMode ? 'div' : 'span'
  return (
    <Tag
      className={cn(
        '[&_.katex-error]:text-red-700',
        displayMode && 'my-5 overflow-x-auto py-1 [&_.katex-display]:my-0'
      )}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX produces markup from a non-executable math string.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

const Marked = ({ marks, children }: { marks: string[]; children: ReactNode }) => {
  let node = children
  for (const mark of marks) {
    if (mark === 'strong') node = <strong className="font-semibold text-zinc-950">{node}</strong>
    if (mark === 'emphasis') node = <em>{node}</em>
    if (mark === 'strikethrough') node = <del>{node}</del>
    if (mark === 'code') {
      node = (
        <code className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[0.88em] text-zinc-800">
          {node}
        </code>
      )
    }
  }
  return node
}

const EvidenceInspector = ({
  evidence,
  context,
  claimId,
  title,
}: {
  evidence: EvidenceItem[]
  context: RenderContext
  claimId: string
  title: string
}) => {
  const claim = context.attribution.claims.find((candidate) => candidate.claim_id === claimId)
  const assessment = context.assessmentByClaimId.get(claimId)
  return (
    <section aria-label={title} className="max-h-[min(34rem,70vh)] overflow-y-auto">
      <header className="border-b border-zinc-200/70 px-4 pb-3 pt-4">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-400">
              Claim evidence
            </p>
            <h3 className="mt-1 text-[13px] font-medium leading-5 text-zinc-950">
              {claim?.claim_text ?? 'Attributed claim'}
            </h3>
          </div>
          {assessment ? (
            <span
              className={cn(
                'shrink-0 rounded-full px-2 py-1 text-[10px] font-medium ring-1 ring-inset',
                statusTone[assessment.status]
              )}
            >
              {statusCopy[assessment.status]}
            </span>
          ) : null}
        </div>
      </header>
      <div className="divide-y divide-zinc-200/70">
        {evidence.map((item) => {
          const spans = item.source_span_ids.flatMap((spanId) => {
            const span = context.attribution.evidence_spans.find(
              (candidate) => candidate.span_id === spanId
            )
            return span ? [span] : []
          })
          const sources = new Map(
            spans.flatMap((span) => {
              const source = context.attribution.sources.find(
                (candidate) => candidate.source_id === span.source_id
              )
              return source ? [[source.source_id, source] as const] : []
            })
          )
          return (
            <article key={item.evidence_id} className="px-4 py-3.5">
              <div className="flex items-baseline justify-between gap-4">
                <div>
                  <p className="text-[12px] font-medium text-zinc-950">{item.label}</p>
                  <p className="mt-0.5 text-[15px] font-semibold tabular-nums text-zinc-950">
                    {item.display_value}
                  </p>
                </div>
                <span className="text-[10px] font-medium uppercase tracking-[0.1em] text-zinc-400">
                  {sourceLabel(item.source)}
                </span>
              </div>
              <dl className="mt-3 grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[11px] leading-4">
                <dt className="text-zinc-400">Tool</dt>
                <dd className="break-all text-zinc-700">{item.tool_name}</dd>
                <dt className="text-zinc-400">Locator</dt>
                <dd className="break-all font-mono text-[10px] text-zinc-700">{item.locator}</dd>
                <dt className="text-zinc-400">Revision</dt>
                <dd className="break-all font-mono text-[10px] text-zinc-700">
                  {item.source_revision}
                </dd>
                {item.captured_at ? (
                  <>
                    <dt className="text-zinc-400">Captured</dt>
                    <dd className="text-zinc-700">{item.captured_at}</dd>
                  </>
                ) : null}
                {item.quantity ? (
                  <>
                    <dt className="text-zinc-400">Canonical</dt>
                    <dd className="font-mono text-[10px] text-zinc-700">
                      {item.quantity.decimal_value} {item.quantity.canonical_unit}
                    </dd>
                  </>
                ) : null}
              </dl>
              {[...sources.values()].map((source) => (
                <div key={source.source_id} className="mt-3 border-l border-zinc-200 pl-3">
                  {source.uri && isSafeHref(source.uri) ? (
                    <a
                      href={source.uri}
                      target={source.uri.startsWith('http') ? '_blank' : undefined}
                      rel={source.uri.startsWith('http') ? 'noreferrer' : undefined}
                      className="text-[11px] font-medium text-zinc-800 underline decoration-zinc-300 underline-offset-2 hover:decoration-zinc-700"
                    >
                      {source.title}
                    </a>
                  ) : (
                    <p className="text-[11px] font-medium text-zinc-800">{source.title}</p>
                  )}
                  <p className="mt-0.5 text-[10px] text-zinc-400">{source.source_revision}</p>
                </div>
              ))}
            </article>
          )
        })}
      </div>
    </section>
  )
}

const EvidencePopover = ({
  children,
  evidence,
  context,
  claimId,
  label,
  title,
}: {
  children: ReactNode
  evidence: EvidenceItem[]
  context: RenderContext
  claimId: string
  label: string
  title: string
}) => (
  <Popover>
    <PopoverTrigger asChild>
      <button
        type="button"
        aria-label={label}
        className="rounded-[3px] outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2"
        onClick={() => context.onEvidenceSelect?.(evidence[0]?.evidence_id ?? '')}
      >
        {children}
      </button>
    </PopoverTrigger>
    <PopoverContent
      aria-label={title}
      align="start"
      sideOffset={7}
      className="w-[min(26rem,calc(100vw-2rem))] overflow-hidden rounded-xl border-zinc-200 bg-white p-0 shadow-[0_22px_60px_-24px_rgba(0,0,0,0.32)]"
    >
      <EvidenceInspector evidence={evidence} context={context} claimId={claimId} title={title} />
    </PopoverContent>
  </Popover>
)

const renderInline = (inline: InlineNode, context: RenderContext): ReactNode => {
  if (inline.type === 'text') {
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        {inline.text}
      </Marked>
    )
  }
  if (inline.type === 'link') {
    if (!isSafeHref(inline.href)) throw new ProtocolViolation(`Unsafe answer link "${inline.href}"`)
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        <a
          href={inline.href}
          title={inline.title ?? undefined}
          target={inline.href.startsWith('http') ? '_blank' : undefined}
          rel={inline.href.startsWith('http') ? 'noreferrer' : undefined}
          className="font-medium text-zinc-900 underline decoration-zinc-300 underline-offset-4 transition-colors hover:decoration-zinc-900"
        >
          {inline.text}
        </a>
      </Marked>
    )
  }
  if (inline.type === 'inline_math')
    return <MathMarkup key={inline.node_id} value={inline.value} displayMode={false} />
  if (inline.type === 'soft_break') return ' '
  if (inline.type === 'hard_break') return <br key={inline.node_id} />

  if (inline.type === 'evidence_value') {
    const evidence = context.evidenceById.get(inline.evidence_id)
    if (!evidence) throw new ProtocolViolation(`Unknown evidence "${inline.evidence_id}"`)
    const assessment = context.assessmentByClaimId.get(inline.claim_id)
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        <EvidencePopover
          evidence={[evidence]}
          context={context}
          claimId={inline.claim_id}
          label={`Inspect evidence for ${evidence.label}`}
          title={`Evidence for ${evidence.label}`}
        >
          <span
            data-evidence-id={evidence.evidence_id}
            data-claim-status={assessment?.status ?? 'unassessed'}
            className={cn(
              'cursor-pointer tabular-nums underline decoration-1 decoration-dotted underline-offset-[5px] transition-colors',
              assessment?.status === 'contradicted'
                ? 'text-red-800 decoration-red-400 hover:decoration-red-700'
                : assessment?.status === 'unsupported'
                  ? 'text-amber-900 decoration-amber-400 hover:decoration-amber-700'
                  : 'text-zinc-950 decoration-zinc-400 hover:decoration-zinc-900'
            )}
          >
            {evidence.display_value}
          </span>
        </EvidencePopover>
      </Marked>
    )
  }

  const evidence = inline.evidence_ids.map((evidenceId) => {
    const item = context.evidenceById.get(evidenceId)
    if (!item) throw new ProtocolViolation(`Unknown evidence "${evidenceId}"`)
    return item
  })
  return (
    <EvidencePopover
      key={inline.node_id}
      evidence={evidence}
      context={context}
      claimId={inline.claim_id}
      label={`Inspect ${evidence.length} ${evidence.length === 1 ? 'source' : 'sources'}`}
      title="Evidence for this claim"
    >
      <sup className="ml-1 inline-flex min-w-4 cursor-pointer items-center justify-center rounded-full bg-zinc-100 px-1.5 py-0.5 text-[9px] font-semibold leading-none text-zinc-600 ring-1 ring-inset ring-zinc-200 transition-colors hover:bg-zinc-900 hover:text-white hover:ring-zinc-900">
        {evidence.length === 1 ? '1' : evidence.length}
      </sup>
    </EvidencePopover>
  )
}

const InlineSequence = ({
  inlines,
  context,
}: { inlines: InlineNode[]; context: RenderContext }) => (
  <>{inlines.map((inline) => renderInline(inline, context))}</>
)

const JsonArtifact = ({ artifact }: { artifact: ArtifactPayload }) => (
  <pre className="my-5 max-h-[32rem] overflow-auto rounded-xl border border-zinc-200 bg-zinc-950 p-4 font-mono text-[11px] leading-5 text-zinc-100">
    {JSON.stringify(artifact.data, null, 2)}
  </pre>
)

const Artifact = ({ artifact }: { artifact: ArtifactPayload }) => {
  if (
    artifact.kind === 'table' &&
    artifact.data &&
    typeof artifact.data === 'object' &&
    !Array.isArray(artifact.data)
  ) {
    const data = artifact.data as Record<string, unknown>
    const columns = Array.isArray(data.columns)
      ? data.columns.filter(
          (column): column is Record<string, unknown> =>
            !!column && typeof column === 'object' && !Array.isArray(column)
        )
      : []
    const rows = Array.isArray(data.rows)
      ? data.rows.filter(
          (row): row is Record<string, unknown> =>
            !!row && typeof row === 'object' && !Array.isArray(row)
        )
      : []
    return (
      <figure className="my-6 overflow-hidden rounded-xl border border-zinc-200 bg-white">
        {artifact.title ? (
          <figcaption className="border-b border-zinc-200 px-4 py-3 text-[12px] font-medium text-zinc-800">
            {artifact.title}
          </figcaption>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] border-collapse text-left">
            <thead className="bg-zinc-50">
              <tr>
                {columns.map((column) => (
                  <th
                    key={String(column.key)}
                    className="border-b border-zinc-200 px-4 py-2.5 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-500"
                  >
                    {String(column.label ?? column.key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr
                  key={String(row.id ?? index)}
                  className="border-b border-zinc-100 last:border-0"
                >
                  {columns.map((column) => (
                    <td key={String(column.key)} className="px-4 py-3 text-[12px] text-zinc-800">
                      {String(row[String(column.key)] ?? '—')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </figure>
    )
  }
  if (typeof artifact.data === 'string') {
    return (
      <figure className="my-5 rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3">
        {artifact.title ? (
          <figcaption className="mb-2 text-[11px] font-medium text-zinc-500">
            {artifact.title}
          </figcaption>
        ) : null}
        <pre className="whitespace-pre-wrap font-[inherit] text-[13px] leading-6 text-zinc-800">
          {artifact.data}
        </pre>
      </figure>
    )
  }
  return <JsonArtifact artifact={artifact} />
}

const renderBlock = (block: AnswerBlock, context: RenderContext): ReactNode => {
  if (block.type === 'paragraph')
    return (
      <p
        key={block.block_id}
        className="mb-4 text-[14px] font-normal leading-7 text-zinc-900 last:mb-0"
      >
        <InlineSequence inlines={block.inlines} context={context} />
      </p>
    )
  if (block.type === 'heading') {
    const contents = <InlineSequence inlines={block.inlines} context={context} />
    if (block.level === 1)
      return (
        <h1
          key={block.block_id}
          className="mb-5 mt-10 text-[22px] font-medium tracking-tight text-zinc-950 first:mt-0"
        >
          {contents}
        </h1>
      )
    if (block.level === 2)
      return (
        <h2
          key={block.block_id}
          className="mb-4 mt-8 text-[18px] font-medium tracking-tight text-zinc-950 first:mt-0"
        >
          {contents}
        </h2>
      )
    if (block.level === 3)
      return (
        <h3
          key={block.block_id}
          className="mb-3 mt-7 text-[15px] font-semibold tracking-tight text-zinc-950 first:mt-0"
        >
          {contents}
        </h3>
      )
    return (
      <h4
        key={block.block_id}
        className="mb-2 mt-6 text-[13px] font-semibold uppercase tracking-[0.06em] text-zinc-700 first:mt-0"
      >
        {contents}
      </h4>
    )
  }
  if (block.type === 'code_block')
    return (
      <pre
        key={block.block_id}
        className="my-5 overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-950 p-4 font-mono text-[12px] leading-5 text-zinc-100"
      >
        <code data-language={block.language ?? undefined}>{block.value}</code>
      </pre>
    )
  if (block.type === 'math_block')
    return <MathMarkup key={block.block_id} value={block.value} displayMode />
  if (block.type === 'thematic_break')
    return <hr key={block.block_id} className="my-7 border-zinc-200" />
  if (block.type === 'notice')
    return (
      <aside
        key={block.block_id}
        className={cn(
          'my-5 rounded-r-lg border-l-2 px-4 py-3 text-[13px] leading-6',
          block.tone === 'error'
            ? 'border-red-500 bg-red-50 text-red-900'
            : block.tone === 'warning'
              ? 'border-amber-500 bg-amber-50 text-amber-950'
              : 'border-zinc-400 bg-zinc-50 text-zinc-800'
        )}
      >
        <InlineSequence inlines={block.inlines} context={context} />
      </aside>
    )
  if (block.type === 'blockquote')
    return (
      <blockquote key={block.block_id} className="my-5 border-l border-zinc-300 pl-4 text-zinc-700">
        {block.blocks.map((child) => renderBlock(child, context))}
      </blockquote>
    )
  if (block.type === 'list') {
    const Tag = block.ordered ? 'ol' : 'ul'
    return (
      <Tag
        key={block.block_id}
        start={block.ordered ? (block.start ?? undefined) : undefined}
        className={cn(
          'my-4 space-y-2 pl-5 text-[14px] leading-7 text-zinc-900',
          block.ordered ? 'list-decimal' : 'list-disc'
        )}
      >
        {block.items.map((item) => (
          <li key={item.item_id} className="pl-1 marker:text-zinc-400">
            {item.blocks.map((child) => renderBlock(child, context))}
          </li>
        ))}
      </Tag>
    )
  }
  if (block.type === 'table')
    return (
      <div key={block.block_id} className="my-6 overflow-x-auto">
        <table className="w-full min-w-[36rem] border-collapse text-left">
          <thead>
            <tr className="border-b border-zinc-300">
              {block.header.map((cell) => (
                <th
                  key={cell.cell_id}
                  className="px-3 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500 first:pl-0"
                >
                  <InlineSequence inlines={cell.inlines} context={context} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.map((row, rowIndex) => (
              <tr
                key={`${block.block_id}-row-${rowIndex}`}
                className="border-b border-zinc-200 last:border-0"
              >
                {row.map((cell) => (
                  <td
                    key={cell.cell_id}
                    className="px-3 py-3 align-top text-[13px] leading-5 text-zinc-800 first:pl-0"
                  >
                    <InlineSequence inlines={cell.inlines} context={context} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  if (block.type === 'artifact_ref') {
    const artifact = context.artifactsById.get(block.artifact_id)
    if (!artifact) throw new ProtocolViolation(`Unknown artifact "${block.artifact_id}"`)
    return (
      <section key={block.block_id} data-answer-artifact={block.artifact_id}>
        {context.renderArtifactRef?.(artifact) ?? <Artifact artifact={artifact} />}
      </section>
    )
  }
  const proposal = context.renderProposalRef?.(block.group_id)
  if (proposal === undefined || proposal === null)
    throw new ProtocolViolation(`Unknown proposal group "${block.group_id}"`)
  return (
    <section key={block.block_id} data-answer-proposal={block.group_id}>
      {proposal}
    </section>
  )
}

export const AttributedAnswerRenderer = ({
  answer,
  artifacts = [],
  renderArtifactRef,
  renderProposalRef,
  onEvidenceSelect,
  className,
}: AttributedAnswerRendererProps) => {
  const parsed = useMemo<AttributedAnswer>(() => parseAttributedAnswer(answer), [answer])
  const context = useMemo<RenderContext>(
    () => ({
      attribution: parsed.attribution,
      evidenceById: new Map(parsed.attribution.evidence.map((item) => [item.evidence_id, item])),
      assessmentByClaimId: new Map(
        parsed.attribution.assessments
          .filter((assessment) => assessment.authoritative)
          .map((assessment) => [assessment.claim_id, assessment])
      ),
      artifactsById: new Map(artifacts.map((artifact) => [artifact.artifact_id, artifact])),
      renderArtifactRef,
      renderProposalRef,
      onEvidenceSelect,
    }),
    [artifacts, onEvidenceSelect, parsed.attribution, renderArtifactRef, renderProposalRef]
  )

  if (parsed.document.visibility === 'transient') return null

  return (
    <article
      className={cn('attributed-answer min-w-0 max-w-none text-zinc-900', className)}
      data-answer-document={parsed.document.document_id}
      data-answer-revision={parsed.document.revision}
    >
      {parsed.document.blocks.map((block) => renderBlock(block, context))}
    </article>
  )
}

export const attributedAnswerFromParts = (
  document: AnswerDocument,
  attribution: AttributionGraphSnapshot
): AttributedAnswer => parseAttributedAnswer({ document, attribution })
