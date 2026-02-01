import React from 'react'
import { cn } from '../../lib/utils'

/**
 * Citation System - Supports STRICT formats only:
 * 
 * 1. Vestry 3-Part Citations (ONLY format for data citations):
 *    Format: [[label:value:source]]
 *    - label: What the value represents (e.g., "Assets", "Runway")
 *    - value: The numeric value with currency/unit (e.g., "HKD 3.48M")
 *    - source: MUST be one of: quant, calc, scout (case-insensitive)
 *    
 *    Sources:
 *    - quant: Raw ledger data (emerald green) - assets, liabilities, runway
 *    - calc: Calculated/derived values (amber) - opportunity cost, projections
 *    - scout: Market data from web search (blue) - prices, rates
 *    
 *    Examples:
 *    - [[Assets:HKD 3.48M:quant]] ✓
 *    - [[Opportunity Cost:HKD 61,965:calc]] ✓
 *    - [[HKD 3.48M:quant]] ✗ (missing label - will NOT be highlighted)
 * 
 * 2. x.ai Inline Citations: [[N]](url)
 *    Format: [[1]](https://example.com)
 *    - Web sources: blue badge with link icon
 *    - X/Twitter sources: purple badge with X icon
 * 
 * 3. Bare Citations: [N]
 *    Format: [1], [41] - standalone reference numbers
 *    Renders as superscript reference indicators
 * 
 * 4. Grok XML Citations:
 *    Format: <grok:render type="render_inline_citation"><argument name="citation_id">N</argument></grok:render>
 *    Renders as superscript reference indicators (same as bare citations)
 */

/**
 * Parse all citation formats from text
 * Patterns:
 * - Vestry 3-part: [[label:value:source]] e.g. [[Assets:HKD 3.48M:quant]]
 *   ONLY matches when source is quant/calc/scout (case-insensitive)
 * - x.ai with URL: [[N]](url) e.g. [[1]](https://example.com)
 * - Bare citation: [N] e.g. [1], [41] (standalone reference number)
 * - Grok XML: <grok:render type="render_inline_citation"><argument name="citation_id">N</argument></grok:render>
 */
export const parseCitations = (text: string): React.ReactNode => {
  // Combined pattern to match valid formats only
  // 1. Three-part with valid source: [[label:value:quant|calc|scout]]
  // 2. x.ai with URL: [[N]](url)
  // 3. Bare citation: [N] (not inside [[ ]])
  // 4. Grok XML citation: <grok:render type="render_inline_citation"><argument name="citation_id">N</argument></grok:render>
  const combinedRegex = /\[\[([^:\]]+):([^:\]]+):(quant|calc|scout)\]\]|\[\[(\d+)\]\]\(([^)]+)\)|\[(\d+)\](?!\()|<grok:render\s+type="render_inline_citation">\s*<argument\s+name="citation_id">(\d+)<\/argument>\s*<\/grok:render>/gi
  const parts: React.ReactNode[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null

  const sourceStyles: Record<string, string> = {
    quant: 'bg-[#D1FAE5] text-[#064e3b]', // Emerald - raw ledger data
    scout: 'bg-[#DBEAFE] text-[#1e3a8a]', // Blue - market/web data
    calc: 'bg-[#FEF3C7] text-[#92400e]',  // Amber - calculated values
  }

  while ((match = combinedRegex.exec(text)) !== null) {
    // Add text before the citation
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index))
    }

    // Check which pattern matched (groups 1-3 = 3-part, 4-5 = x.ai URL, 6 = bare)
    if (match[1] !== undefined && match[2] !== undefined && match[3] !== undefined) {
      // Vestry 3-part format: [[label:value:source]]
      const [, label, value, source] = match
      const style = sourceStyles[source.toLowerCase()] || 'bg-gray-100 text-gray-900'

      parts.push(
        <mark
          key={`vestry3-${match.index}`}
          className={cn(
            'px-1 py-0.5 mx-0.5 rounded-sm font-semibold cursor-default select-none',
            style
          )}
          title={`${label}: ${value} (Source: ${source})`}
        >
          {value}
        </mark>
      )
    } else if (match[4] !== undefined && match[5] !== undefined) {
      // x.ai format with URL: [[N]](url)
      const citationId = match[4]
      const url = match[5]
      
      // Determine source type from URL
      const isXTwitter = url.includes('twitter.com') || url.includes('x.com')
      const sourceStyle = isXTwitter 
        ? 'bg-[#F3E8FF] text-[#7c3aed] hover:bg-[#EDE9FE]'  // Purple for X/Twitter
        : 'bg-[#DBEAFE] text-[#1e3a8a] hover:bg-[#BFDBFE]'  // Blue for web
      
      // Extract domain for display
      let domain = ''
      try {
        domain = new URL(url).hostname.replace('www.', '')
      } catch {
        domain = url.slice(0, 30)
      }

      parts.push(
        <a
          key={`xai-${match.index}`}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className={cn(
            'inline-flex items-center gap-0.5 px-1.5 py-0.5 mx-0.5 rounded-sm text-[11px] font-medium cursor-pointer transition-colors no-underline',
            sourceStyle
          )}
          title={`Source: ${domain}`}
        >
          {isXTwitter ? (
            <svg className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="currentColor">
              <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/>
            </svg>
          ) : (
            <svg className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
            </svg>
          )}
          <span>{citationId}</span>
        </a>
      )
    } else if (match[6] !== undefined) {
      // Bare citation: [N] - display as superscript reference
      const citationId = match[6]
      
      parts.push(
        <sup
          key={`bare-${match.index}`}
          className="text-[10px] font-semibold text-[#1e3a8a] cursor-default select-none"
          title={`Reference [${citationId}]`}
        >
          [{citationId}]
        </sup>
      )
    } else if (match[7] !== undefined) {
      // Grok XML citation: <grok:render type="render_inline_citation">...</grok:render>
      const citationId = match[7]
      
      parts.push(
        <sup
          key={`grok-${match.index}`}
          className="text-[10px] font-semibold text-[#1e3a8a] cursor-default select-none"
          title={`Reference [${citationId}]`}
        >
          [{citationId}]
        </sup>
      )
    }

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
export const CitationText: React.FC<{ children: React.ReactNode }> = ({ children }) => {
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

