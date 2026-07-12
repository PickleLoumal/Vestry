import type React from 'react'
import { useCallback, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'
import type { DataReference } from '@/shared/api/streaming'
import { cn } from '../../lib/utils'
import { CitationText } from './CitationText'
import { DREAM_PROFILE_PATH, linkifyDreamProfileRevisionIds } from './dreamProfileRevisionLink'

interface MarkdownProps {
  content: string
  /** Message-scoped namespace for reference anchors */
  scopeId?: string
  /** Whether to render the formula accordion inline */
  showFormulaAccordion?: boolean
  /** LaTeX formulas for calculation transparency (from Quant engine) */
  formulas?: Record<string, string>
  /** Data source references for citation provenance tracking */
  references?: DataReference[]
}

const QUOTED_STRONG_REGEX = /\*\*([“"「『《‘'])([^*\n]+?)([”"」』》’'])\*\*/g
const OPENING_QUOTE_STRONG_REGEX = /\*\*([“"「『《‘'])([^*\n]+?)\*\*/g
const TRAILING_PUNCT_STRONG_REGEX = /([)\]}>）】》」』”’])\*\*(?=[A-Za-z0-9_\u3400-\u9FFF])/g

const normalizeQuotedStrongMarkdown = (markdown: string): string =>
  markdown
    .replace(QUOTED_STRONG_REGEX, '$1**$2**$3')
    .replace(OPENING_QUOTE_STRONG_REGEX, '$1**$2**')
    .replace(TRAILING_PUNCT_STRONG_REGEX, '**$1')

const responsiveTableClassName = 'w-full min-w-[42rem] table-fixed'
const responsiveTableHeaderCellClassName =
  'px-4 py-2.5 text-left align-top text-[12px] font-medium text-brown-900 tracking-tight whitespace-normal break-words first:pl-0 last:pr-0'
const responsiveTableCellClassName =
  'px-4 py-2.5 align-top text-[14px] font-normal text-brown-900 whitespace-normal break-words first:pl-0 last:pr-0'
const unorderedListClassName = 'my-4 list-outside list-disc space-y-2.5 pl-5'
const orderedListClassName = 'my-4 list-outside list-decimal space-y-2.5 pl-5'
const listItemClassName =
  'pl-1 text-[16px] font-normal text-brown-900 leading-7 marker:font-normal marker:text-brown-500/70 [&>ol]:mt-2 [&>p]:mb-2 [&>p:last-child]:mb-0 [&>ul]:mt-2'

/** Humanize formula names: opportunity_cost_10yr → Opportunity Cost (10yr) */
const humanizeFormulaName = (name: string): string => {
  return name
    .replace(/_/g, ' ')
    .replace(/\b(\d+)(yr|mo|wk|day)\b/gi, '($1$2)')
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

export const Markdown: React.FC<MarkdownProps> = ({
  content,
  scopeId,
  showFormulaAccordion = true,
  formulas,
  references = [],
}) => {
  /** Scroll to reference when citation is clicked */
  const scrollToRef = useCallback(
    (refId: number) => {
      const targetId = scopeId ? `ref-${scopeId}-${refId}` : `ref-${refId}`
      document.getElementById(targetId)?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      })
    },
    [scopeId]
  )

  // Pre-process content to fix common formatting issues from LLM output
  const processedContent = normalizeQuotedStrongMarkdown(
    content
      // CRITICAL: Convert literal \n (backslash-n) to actual newlines
      // This happens when JSON contains \\n which becomes \n in the string
      .replace(/\\n/g, '\n')
      // Normalize legacy Grok inline citation tags into simple reference markers.
      .replace(
        /<grok:render\s+type="render_inline_citation">\s*<argument\s+name="citation_id">(\d+)<\/argument>\s*<\/grok:render>/gi,
        '[$1]'
      )
      // CRITICAL: Escape $ signs used for currency BEFORE remarkMath processes them.
      // Without this, "$1 trillion" opens an unclosed LaTeX scope that corrupts all subsequent
      // content including [[citations]]. remarkMath treats $...$ as inline math.
      // Strategy: Convert currency-$ to "USD" prefix. Only targets $ followed by digits.
      // Order matters: handle compound patterns first, then simple $NUMBER.
      .replace(/US\$\s*(\d)/g, 'USD $1') // US$500 → USD 500
      .replace(
        /\$(\d[\d,]*\.?\d*)\s*(trillion|billion|million|thousand|T|B|M|K|bn|mn)\b/gi, // $1 trillion → USD 1 trillion
        'USD $1 $2'
      )
      .replace(/\$(\d[\d,]*\.?\d*)/g, 'USD $1') // $500 → USD 500
      // Ensure **I. Section** headers have proper line breaks after them
      .replace(/(\*\*[IVX]+\.\s[^*]+\*\*)\s*(?=\S)/g, '$1\n\n')
      // Ensure **Tactical Options:** has proper line breaks
      .replace(/(\*\*Tactical Options:?\*\*)\s*(?=\S)/g, '$1\n\n')
      // Normalize multiple newlines
      .replace(/\n{3,}/g, '\n\n')
  )
  const contentWithDreamRevisionLinks = linkifyDreamProfileRevisionIds(processedContent)

  return (
    <div className="w-full">
      <div className="max-w-none leading-relaxed">
        <ReactMarkdown
          remarkPlugins={[remarkMath, remarkGfm]}
          rehypePlugins={[rehypeKatex]}
          components={{
            p: ({ children }) => (
              <p className="mb-4 last:mb-0 text-[16px] font-normal text-brown-900 leading-7">
                <CitationText references={references} onCitationClick={scrollToRef}>
                  {children}
                </CitationText>
              </p>
            ),
            strong: ({ children }) => {
              // Extract text content safely from children
              const extractText = (node: React.ReactNode): string => {
                if (typeof node === 'string') return node
                if (typeof node === 'number') return String(node)
                if (Array.isArray(node)) return node.map(extractText).join('')
                if (node && typeof node === 'object' && 'props' in node) {
                  const element = node as React.ReactElement<{ children?: React.ReactNode }>
                  return extractText(element.props.children)
                }
                return ''
              }

              const text = extractText(children)

              // Section headers: Roman numeral prefix, numbered prefix (1. 2. 3.), or standalone title-like bold lines
              const isSectionHeader = /^([IVX]+\.\s|\d+\.\s)/.test(text)

              // Subsection / label-like bold: ends with colon, or known section titles
              const isSubsectionLabel =
                /:\s*$/.test(text) ||
                /^(VERDICT|RECOMMENDATION|WARNING|NOTE|RULE|Bull Case|Bear Case|CFO Verdict|Summary|Conclusion)/i.test(
                  text
                )

              if (isSectionHeader) {
                return (
                  <span className="block font-semibold text-brown-900 text-[15px] mt-7 first:mt-0 mb-2 tracking-tight">
                    <CitationText references={references} onCitationClick={scrollToRef}>
                      {children}
                    </CitationText>
                  </span>
                )
              }

              if (isSubsectionLabel) {
                return (
                  <span className="font-semibold text-brown-900">
                    <CitationText references={references} onCitationClick={scrollToRef}>
                      {children}
                    </CitationText>
                  </span>
                )
              }

              // All other bold: render with actual font-weight emphasis
              return (
                <span className="font-semibold text-brown-900">
                  <CitationText references={references} onCitationClick={scrollToRef}>
                    {children}
                  </CitationText>
                </span>
              )
            },
            ul: ({ children }) => <ul className={unorderedListClassName}>{children}</ul>,
            ol: ({ children }) => <ol className={orderedListClassName}>{children}</ol>,
            li: ({ children }) => (
              <li className={listItemClassName}>
                <CitationText references={references} onCitationClick={scrollToRef}>
                  {children}
                </CitationText>
              </li>
            ),
            h1: ({ children }) => (
              <h3 className="text-xl font-medium text-brown-900 mt-10 mb-6 tracking-tight">
                <span className="block pb-3 border-b border-brown-900/[0.06]">{children}</span>
              </h3>
            ),
            h2: ({ children }) => (
              <h4 className="text-lg font-medium text-brown-900 mt-8 mb-4 tracking-tight">
                {children}
              </h4>
            ),
            h3: ({ children }) => {
              // Hide "CFO Decision Memo" title
              const text =
                typeof children === 'string'
                  ? children
                  : Array.isArray(children)
                    ? children.join('')
                    : ''
              if (text.toLowerCase().includes('cfo decision memo')) {
                return null
              }
              return (
                <h3 className="text-[15px] font-semibold text-brown-900 mt-6 mb-3 first:mt-0">
                  {children}
                </h3>
              )
            },
            // Soft divider: 1px line at 6% opacity, matching line-technical
            hr: () => (
              <div className="my-8">
                <div className="line-technical" />
              </div>
            ),
            blockquote: ({ children }) => (
              <blockquote className="border-l border-brown-400/40 pl-6 py-1 my-8 italic text-brown-800 text-lg leading-relaxed">
                {children}
              </blockquote>
            ),
            code: ({ children }) => (
              <code className="bg-brown-20 px-1.5 py-0.5 text-[12px] font-mono text-brown-900 border border-brown-100">
                {children}
              </code>
            ),
            // Handle x.ai inline citations: [[N]](url) becomes <a>[N]</a> after markdown parsing
            a: ({ href, children }) => {
              // Check if this is a citation link (text is [N] format)
              const text =
                typeof children === 'string'
                  ? children
                  : Array.isArray(children) &&
                      children.length === 1 &&
                      typeof children[0] === 'string'
                    ? children[0]
                    : ''
              const isCitation = /^\[\d+\]$/.test(text)

              if (isCitation && href) {
                // Determine source type from URL for styling
                const isXTwitter = href.includes('twitter.com') || href.includes('x.com')
                const textColor = isXTwitter ? 'text-[#7c3aed]' : 'text-brown-600'

                // Extract citation number
                const citationNum = text.replace(/[\[\]]/g, '')

                // Extract domain for tooltip
                let domain = ''
                try {
                  domain = new URL(href).hostname.replace('www.', '')
                } catch {
                  domain = href.slice(0, 30)
                }

                return (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={cn(
                      'relative -top-1 text-[10px] font-semibold cursor-pointer no-underline hover:underline',
                      textColor
                    )}
                    title={`[${citationNum}] ${domain}`}
                  >
                    [{citationNum}]
                  </a>
                )
              }

              if (href === DREAM_PROFILE_PATH) {
                return (
                  <a
                    href={href}
                    title="Open Dream profile"
                    className="inline rounded-sm underline decoration-zinc-300 underline-offset-2 transition-colors hover:decoration-zinc-700 focus-visible:decoration-zinc-900"
                  >
                    {children}
                  </a>
                )
              }

              // Regular link
              return (
                <a
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-brown-600 underline underline-offset-2 decoration-brown-400/40 hover:decoration-brown-600/60"
                >
                  {children}
                </a>
              )
            },
            // Table: borderless Swiss style — whitespace over borders
            table: ({ children }) => (
              <div className="my-6 w-full max-w-full overflow-x-auto">
                <table className={responsiveTableClassName}>{children}</table>
              </div>
            ),
            thead: ({ children }) => (
              <thead className="border-b border-brown-900/[0.08]">{children}</thead>
            ),
            tbody: ({ children }) => <tbody>{children}</tbody>,
            tr: ({ children }) => (
              <tr className="border-b border-brown-900/[0.04] last:border-b-0">{children}</tr>
            ),
            th: ({ children }) => (
              <th className={responsiveTableHeaderCellClassName}>
                <CitationText references={references} onCitationClick={scrollToRef}>
                  {children}
                </CitationText>
              </th>
            ),
            td: ({ children }) => (
              <td className={responsiveTableCellClassName}>
                <CitationText references={references} onCitationClick={scrollToRef}>
                  {children}
                </CitationText>
              </td>
            ),
          }}
        >
          {contentWithDreamRevisionLinks}
        </ReactMarkdown>
      </div>

      {/* Calculation Transparency - Collapsible formula display */}
      {showFormulaAccordion && formulas && Object.keys(formulas).length > 0 && (
        <FormulaAccordion formulas={formulas} />
      )}
    </div>
  )
}

/** Collapsible accordion for displaying calculation formulas */
export const FormulaAccordion: React.FC<{ formulas: Record<string, string> }> = ({ formulas }) => {
  const [isOpen, setIsOpen] = useState(false)

  return (
    <div className="mt-6 border-t border-zinc-100 pt-4">
      <button
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-2 text-[11px] text-zinc-400 hover:text-zinc-600 transition-colors"
      >
        <svg
          aria-hidden="true"
          className={cn('w-3 h-3 transition-transform', isOpen && 'rotate-90')}
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
        </svg>
        Calculation Transparency
        <span className="text-zinc-300">({Object.keys(formulas).length})</span>
      </button>

      {isOpen && (
        <div className="mt-3 pl-5 space-y-2">
          {Object.entries(formulas).map(([name, latex]) => (
            <div key={name} className="flex flex-col">
              <span className="text-[10px] text-zinc-400 tracking-tight mb-0.5">
                {humanizeFormulaName(name)}
              </span>
              <div className="text-[13px] text-zinc-700 katex-display-inline">
                <ReactMarkdown remarkPlugins={[remarkMath]} rehypePlugins={[rehypeKatex]}>
                  {`$${latex}$`}
                </ReactMarkdown>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
