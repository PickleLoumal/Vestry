import React, { useState, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'
import { cn } from '../../lib/utils'
import { CitationText } from './CitationText'
import { ReferenceList } from './ReferenceList'
import type { DataReference } from '@/shared/api/streaming'

interface MarkdownProps {
  content: string
  /** LaTeX formulas for calculation transparency (from Quant engine) */
  formulas?: Record<string, string>
  /** Data source references for citation provenance tracking */
  references?: DataReference[]
}

/** Humanize formula names: opportunity_cost_10yr → Opportunity Cost (10yr) */
const humanizeFormulaName = (name: string): string => {
  return name
    .replace(/_/g, ' ')
    .replace(/\b(\d+)(yr|mo|wk|day)\b/gi, '($1$2)')
    .replace(/\b\w/g, c => c.toUpperCase())
}

export const Markdown: React.FC<MarkdownProps> = ({ content, formulas, references = [] }) => {
  /** Scroll to reference when citation is clicked */
  const scrollToRef = useCallback((refId: number) => {
    document.getElementById(`ref-${refId}`)?.scrollIntoView({
      behavior: 'smooth',
      block: 'center',
    })
  }, [])

  // Pre-process content to fix common formatting issues from LLM output
  const processedContent = content
    // CRITICAL: Convert literal \n (backslash-n) to actual newlines
    // This happens when JSON contains \\n which becomes \n in the string
    .replace(/\\n/g, '\n')
    // Clean Grok XML citations: convert to simple [N] format before Markdown parsing
    .replace(/<grok:render\s+type="render_inline_citation">\s*<argument\s+name="citation_id">(\d+)<\/argument>\s*<\/grok:render>/gi, '[$1]')
    // CRITICAL: Escape $ signs used for currency BEFORE remarkMath processes them.
    // Without this, "$1 trillion" opens an unclosed LaTeX scope that corrupts all subsequent
    // content including [[citations]]. remarkMath treats $...$ as inline math.
    // Strategy: Convert currency-$ to "USD" prefix. Only targets $ followed by digits.
    // Order matters: handle compound patterns first, then simple $NUMBER.
    .replace(/US\$\s*(\d)/g, 'USD $1')                                                      // US$500 → USD 500
    .replace(/\$(\d[\d,]*\.?\d*)\s*(trillion|billion|million|thousand|T|B|M|K|bn|mn)\b/gi,   // $1 trillion → USD 1 trillion
      'USD $1 $2')
    .replace(/\$(\d[\d,]*\.?\d*)/g, 'USD $1')                                               // $500 → USD 500
    // Ensure **I. Section** headers have proper line breaks after them
    .replace(/(\*\*[IVX]+\.\s[^*]+\*\*)\s*(?=\S)/g, '$1\n\n')
    // Ensure **Tactical Options:** has proper line breaks
    .replace(/(\*\*Tactical Options:?\*\*)\s*(?=\S)/g, '$1\n\n')
    // Normalize multiple newlines
    .replace(/\n{3,}/g, '\n\n');
    
  return (
    <div className="w-full">
      <div className="prose prose-sm prose-neutral max-w-none text-black leading-relaxed">
        <ReactMarkdown
          remarkPlugins={[remarkMath]}
          rehypePlugins={[rehypeKatex]}
          components={{
            p: ({ children }) => (
              <p className="mb-4 last:mb-0 text-[16px] font-normal text-black leading-7">
                <CitationText references={references} onCitationClick={scrollToRef}>{children}</CitationText>
              </p>
            ),
            strong: ({ children }) => {
              // Extract text content safely from children
              const extractText = (node: React.ReactNode): string => {
                if (typeof node === 'string') return node;
                if (typeof node === 'number') return String(node);
                if (Array.isArray(node)) return node.map(extractText).join('');
                if (node && typeof node === 'object' && 'props' in node) {
                  const element = node as React.ReactElement<{ children?: React.ReactNode }>;
                  return extractText(element.props.children);
                }
                return '';
              };
              
              const text = extractText(children);
              
              // Check if this is a section header like:
              // - "I. Strategic Context"
              // - "II. Decision Rationale (The Bull Case)"
              // - "III. Risk Analysis (The Bear Case)"
              // - "IV. CFO Verdict"
              // - "V. Sensitivity Analysis"
              const isSectionHeader = /^[IVX]+\.\s/.test(text);
              
              // Also check for common section patterns without Roman numerals
              const isSectionTitle = /^(Strategic Context|Decision Rationale|Risk Analysis|CFO Verdict|Bull Case|Bear Case|Sensitivity Analysis)/i.test(text);
              
              // Check if this is Tactical Options header
              const isTacticalOptions = /^Tactical Options:?$/i.test(text);
              
              if (isSectionHeader || isSectionTitle) {
                return (
                  <span className="block font-semibold text-black text-[15px] mt-6 first:mt-0 mb-2 tracking-tight">
                    <CitationText references={references} onCitationClick={scrollToRef}>{children}</CitationText>
                  </span>
                );
              }
              
              if (isTacticalOptions) {
                return (
                  <span className="block font-semibold text-black text-[15px] mt-8 mb-3 tracking-tight border-t border-zinc-200 pt-6">
                    <CitationText references={references} onCitationClick={scrollToRef}>{children}</CitationText>
                  </span>
                );
              }
              
              // Non-section bold text: render without bold (minimalist style)
              return (
                <span className="text-black">
                  <CitationText references={references} onCitationClick={scrollToRef}>{children}</CitationText>
                </span>
              );
            },
            ul: ({ children }) => <ul className="list-disc pl-5 mb-4 space-y-2">{children}</ul>,
            ol: ({ children }) => <ol className="list-decimal pl-5 mb-4 space-y-3">{children}</ol>,
            li: ({ children }) => (
              <li className="text-[16px] font-normal text-black leading-7 pl-1">
                <CitationText references={references} onCitationClick={scrollToRef}>{children}</CitationText>
              </li>
            ),
            h1: ({ children }) => <h3 className="text-xl font-medium text-black mt-10 mb-6 tracking-tight border-b border-[#F5F5F5] pb-2">{children}</h3>,
            h2: ({ children }) => <h4 className="text-lg font-medium text-black mt-8 mb-4 tracking-tight">{children}</h4>,
            h3: ({ children }) => {
              // Hide "CFO Decision Memo" title
              const text = typeof children === 'string' ? children : 
                Array.isArray(children) ? children.join('') : '';
              if (text.toLowerCase().includes('cfo decision memo')) {
                return null;
              }
              return <h3 className="text-[15px] font-semibold text-black mt-6 mb-3 first:mt-0">{children}</h3>;
            },
            blockquote: ({ children }) => (
              <blockquote className="border-l-2 border-black pl-6 py-1 my-8 italic text-[#444] text-lg leading-relaxed">
                {children}
              </blockquote>
            ),
            code: ({ children }) => (
              <code className="bg-[#F5F5F5] px-1.5 py-0.5 text-[12px] font-mono text-black border border-[#E6E6E6]">
                {children}
              </code>
            ),
            // Handle x.ai inline citations: [[N]](url) becomes <a>[N]</a> after markdown parsing
            a: ({ href, children }) => {
              // Check if this is a citation link (text is [N] format)
              const text = typeof children === 'string' ? children : 
                (Array.isArray(children) && children.length === 1 && typeof children[0] === 'string') 
                  ? children[0] : '';
              const isCitation = /^\[\d+\]$/.test(text);
              
              if (isCitation && href) {
                // Determine source type from URL for styling
                const isXTwitter = href.includes('twitter.com') || href.includes('x.com');
                const textColor = isXTwitter ? 'text-[#7c3aed]' : 'text-[#1e3a8a]';
                
                // Extract citation number
                const citationNum = text.replace(/[\[\]]/g, '');
                
                // Extract domain for tooltip
                let domain = '';
                try {
                  domain = new URL(href).hostname.replace('www.', '');
                } catch {
                  domain = href.slice(0, 30);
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
                );
              }
              
              // Regular link
              return (
                <a 
                  href={href} 
                  target="_blank" 
                  rel="noopener noreferrer"
                  className="text-[#1e3a8a] underline hover:text-[#1e40af]"
                >
                  {children}
                </a>
              );
            },
          }}
        >
          {processedContent}
        </ReactMarkdown>
      </div>

      {/* Calculation Transparency - Collapsible formula display */}
      {formulas && Object.keys(formulas).length > 0 && (
        <FormulaAccordion formulas={formulas} />
      )}

      {/* Reference List - Citation provenance tracking */}
      <ReferenceList references={references} />
    </div>
  )
}

/** Collapsible accordion for displaying calculation formulas */
const FormulaAccordion: React.FC<{ formulas: Record<string, string> }> = ({ formulas }) => {
  const [isOpen, setIsOpen] = useState(false)
  
  return (
    <div className="mt-6 border-t border-zinc-100 pt-4">
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-2 text-[11px] text-zinc-400 hover:text-zinc-600 transition-colors"
      >
        <svg
          className={cn(
            "w-3 h-3 transition-transform",
            isOpen && "rotate-90"
          )}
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
                <ReactMarkdown
                  remarkPlugins={[remarkMath]}
                  rehypePlugins={[rehypeKatex]}
                >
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
