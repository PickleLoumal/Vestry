import React from 'react'
import ReactMarkdown from 'react-markdown'
import type { MarkdownWidget } from './types'
import { cn } from '../../lib/utils'
import { CitationText } from './CitationText'

export const Markdown: React.FC<MarkdownWidget> = ({ content }) => {
  // Pre-process content to fix common formatting issues from LLM output
  const processedContent = content
    // CRITICAL: Convert literal \n (backslash-n) to actual newlines
    // This happens when JSON contains \\n which becomes \n in the string
    .replace(/\\n/g, '\n')
    // Clean Grok XML citations: convert to simple [N] format before Markdown parsing
    .replace(/<grok:render\s+type="render_inline_citation">\s*<argument\s+name="citation_id">(\d+)<\/argument>\s*<\/grok:render>/gi, '[$1]')
    // Ensure **I. Section** headers have proper line breaks after them
    .replace(/(\*\*[IVX]+\.\s[^*]+\*\*)\s*(?=\S)/g, '$1\n\n')
    // Normalize multiple newlines
    .replace(/\n{3,}/g, '\n\n');
    
  return (
    <div className="w-full">
      <div className="prose prose-sm prose-neutral max-w-none text-black leading-relaxed">
        <ReactMarkdown
          components={{
            p: ({ children }) => (
              <p className="mb-4 last:mb-0 text-[16px] font-normal text-black leading-7">
                <CitationText>{children}</CitationText>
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
              const isSectionHeader = /^[IVX]+\.\s/.test(text);
              
              // Also check for common section patterns without Roman numerals
              const isSectionTitle = /^(Strategic Context|Decision Rationale|Risk Analysis|CFO Verdict|Bull Case|Bear Case)/i.test(text);
              
              if (isSectionHeader || isSectionTitle) {
                return (
                  <span className="block font-semibold text-black text-[15px] mt-6 first:mt-0 mb-2 tracking-tight">
                    <CitationText>{children}</CitationText>
                  </span>
                );
              }
              
              // Non-section bold text: render without bold (minimalist style)
              return (
                <span className="text-black">
                  <CitationText>{children}</CitationText>
                </span>
              );
            },
            ul: ({ children }) => <ul className="list-none pl-0 mb-4 space-y-3">{children}</ul>,
            li: ({ children }) => (
              <li className="flex gap-3 text-[15px] font-normal text-black/80">
                <span className="text-black font-medium text-[10px] pt-1.5">•</span>
                <span><CitationText>{children}</CitationText></span>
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
              return <h5 className="text-[11px] font-medium text-zinc-500 mt-4 mb-3 first:mt-0">{children}</h5>;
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
    </div>
  )
}
