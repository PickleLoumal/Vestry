import katex from 'katex'
import 'katex/dist/katex.min.css'
import { useMemo, useState } from 'react'

import { cn } from '@/lib/utils'

const humanizeFormulaName = (name: string): string =>
  name
    .replace(/_/g, ' ')
    .replace(/\b(\d+)(yr|mo|wk|day)\b/gi, '($1$2)')
    .replace(/\b\w/g, (character) => character.toUpperCase())

const FormulaMarkup = ({ label, expression }: { label: string; expression: string }) => {
  const html = useMemo(
    () =>
      katex.renderToString(expression, {
        displayMode: false,
        throwOnError: false,
        strict: 'warn',
      }),
    [expression]
  )

  return (
    <div
      aria-label={`${label}: ${expression}`}
      className="overflow-x-auto text-[13px] text-strong [&_.katex-error]:text-red-ink"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX emits inert markup from the formula expression.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

export const FormulaAccordion = ({ formulas }: { formulas: Record<string, string> }) => {
  const [isOpen, setIsOpen] = useState(false)
  const entries = Object.entries(formulas)

  return (
    <div className="mt-6 border-t border-border-soft pt-4">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((current) => !current)}
        className="flex items-center gap-2 text-[11px] text-subtle transition-colors hover:text-secondary-text"
      >
        <svg
          aria-hidden="true"
          className={cn('h-3 w-3 transition-transform', isOpen && 'rotate-90')}
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
        </svg>
        Calculation Transparency
        <span className="text-disabled">({entries.length})</span>
      </button>

      {isOpen ? (
        <div className="mt-3 space-y-2 pl-5">
          {entries.map(([name, expression]) => {
            const label = humanizeFormulaName(name)
            return (
              <div key={name} className="flex flex-col">
                <span className="mb-0.5 text-[10px] tracking-tight text-subtle">{label}</span>
                <FormulaMarkup label={label} expression={expression} />
              </div>
            )
          })}
        </div>
      ) : null}
    </div>
  )
}
