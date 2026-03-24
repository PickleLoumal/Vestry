import 'katex/dist/katex.min.css'

import { Fragment, useMemo } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'

import type { AnalysisPart, FactRow } from '@/shared/api/streaming'

import { FactSpan } from './FactSpan'

interface AnalysisRendererProps {
  parts?: AnalysisPart[] | null
  facts?: FactRow[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}

const InlineMarkdown = ({ text }: { text: string }) => (
  <ReactMarkdown
    remarkPlugins={[remarkMath, remarkGfm]}
    rehypePlugins={[rehypeKatex]}
    components={{
      p: ({ children }) => <>{children}</>,
      strong: ({ children }) => <strong className="font-semibold text-zinc-900">{children}</strong>,
      em: ({ children }) => <em>{children}</em>,
      code: ({ children }) => (
        <code className="rounded-sm bg-zinc-100 px-1 py-0.5 font-mono text-[12px] text-zinc-900">
          {children}
        </code>
      ),
      a: ({ href, children }) =>
        href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-zinc-700 underline underline-offset-2"
          >
            {children}
          </a>
        ) : (
          <>{children}</>
        ),
    }}
  >
    {text}
  </ReactMarkdown>
)

export const AnalysisRenderer = ({
  parts,
  facts = [],
  selectedFactId,
  onFactSelect,
}: AnalysisRendererProps) => {
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])

  if (!parts?.length) {
    return null
  }

  return (
    <div className="w-full">
      <div className="max-w-none text-[16px] font-normal text-zinc-900 leading-7">
        {parts.map((part, index) => {
          if (part.type === 'text') {
            return (
              <Fragment key={`text-${index}`}>
                <InlineMarkdown text={part.text} />
              </Fragment>
            )
          }

          const fact = factLookup.get(part.fact_id)
          if (!fact) {
            return (
              <span key={`ref-${index}`} data-fact-id={part.fact_id} className="text-zinc-400">
                [{part.fact_id}]
              </span>
            )
          }

          return (
            <FactSpan
              key={`ref-${index}`}
              fact={fact}
              selected={selectedFactId === fact.id}
              onSelect={onFactSelect}
            />
          )
        })}
      </div>
    </div>
  )
}

export const NarrativeRenderer = AnalysisRenderer
