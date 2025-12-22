import React from 'react'
import ReactMarkdown from 'react-markdown'
import type { MarkdownWidget } from './types'
import { cn } from '../../lib/utils'

/**
 * Parse inline citations in format [[label:value:source]]
 * Returns React elements with appropriate styling based on source type
 */
const parseCitations = (text: string): React.ReactNode => {
  // Match [[label:value:source]] pattern
  const citationRegex = /\[\[([^:]+):([^:]+):([^\]]+)\]\]/g
  const parts: React.ReactNode[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null

  while ((match = citationRegex.exec(text)) !== null) {
    // Add text before the citation
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index))
    }

    const [, label, value, source] = match
    const sourceStyles: Record<string, string> = {
      quant: 'bg-emerald-50 text-emerald-800 border-emerald-200', // Real ledger data
      scout: 'bg-blue-50 text-blue-800 border-blue-200',          // Market intelligence
      calc: 'bg-amber-50 text-amber-800 border-amber-200',        // Calculated/derived
    }
    const sourceLabels: Record<string, string> = {
      quant: 'Ledger',
      scout: 'Market',
      calc: 'Calc',
    }

    const style = sourceStyles[source] || 'bg-gray-50 text-gray-800 border-gray-200'
    const sourceLabel = sourceLabels[source] || source

    parts.push(
      <span
        key={`${match.index}-${label}`}
        className={cn(
          'inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[13px] font-medium mx-0.5',
          style
        )}
        title={`${label}: ${value} (Source: ${sourceLabel})`}
      >
        <span className="font-semibold">{value}</span>
        <span className="text-[9px] font-mono opacity-60 uppercase">{sourceLabel}</span>
      </span>
    )

    lastIndex = match.index + match[0].length
  }

  // Add remaining text
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex))
  }

  return parts.length > 0 ? parts : text
}

/**
 * Custom text renderer that handles inline citations
 */
const CitationText: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  if (typeof children === 'string') {
    return <>{parseCitations(children)}</>
  }
  
  // Handle array of children (React.Children)
  if (Array.isArray(children)) {
    return (
      <>
        {children.map((child, i) => 
          typeof child === 'string' ? (
            <React.Fragment key={i}>{parseCitations(child)}</React.Fragment>
          ) : (
            <React.Fragment key={i}>{child}</React.Fragment>
          )
        )}
      </>
    )
  }

  return <>{children}</>
}

export const Markdown: React.FC<MarkdownWidget> = ({ title, content }) => {
  return (
    <div className="w-full py-2">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] mb-4">
          {title}
        </div>
      )}
      <div className="prose prose-sm prose-neutral max-w-none font-sans text-black leading-relaxed">
        <ReactMarkdown
          components={{
            p: ({ children }) => (
              <p className="mb-4 last:mb-0 text-[16px] font-normal text-black leading-7">
                <CitationText>{children}</CitationText>
              </p>
            ),
            strong: ({ children }) => (
              <span className="font-semibold text-black">
                <CitationText>{children}</CitationText>
              </span>
            ),
            ul: ({ children }) => <ul className="list-none pl-0 mb-4 space-y-3">{children}</ul>,
            li: ({ children }) => (
              <li className="flex gap-3 text-[15px] font-normal text-black/80">
                <span className="text-black font-mono text-[10px] pt-1.5">•</span>
                <span><CitationText>{children}</CitationText></span>
              </li>
            ),
            h1: ({ children }) => <h3 className="text-xl font-serif font-medium text-black mt-10 mb-6 tracking-tight border-b border-[#F5F5F5] pb-2">{children}</h3>,
            h2: ({ children }) => <h4 className="text-lg font-serif font-medium text-black mt-8 mb-4 tracking-tight">{children}</h4>,
            h3: ({ children }) => <h5 className="text-[10px] font-mono uppercase tracking-widest text-[#999] mt-6 mb-3">{children}</h5>,
            blockquote: ({ children }) => (
              <blockquote className="border-l-2 border-black pl-6 py-1 my-8 italic text-[#444] font-serif text-lg leading-relaxed">
                {children}
              </blockquote>
            ),
            code: ({ children }) => (
              <code className="bg-[#F5F5F5] px-1.5 py-0.5 text-[12px] font-mono text-black border border-[#E6E6E6]">
                {children}
              </code>
            ),
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
    </div>
  )
}
