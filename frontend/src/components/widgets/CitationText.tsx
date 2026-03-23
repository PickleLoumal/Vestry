import React, { useMemo, type CSSProperties } from 'react'
import { cn } from '../../lib/utils'
import type { DataReference, VerifiedClaim } from '@/shared/api/streaming'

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
 *    Note: As of v8.0, Strategist no longer generates these inline.
 *    Guardian injects them post-hoc after verification (Phase 2).
 *    This parser remains for backward compat with historical messages
 *    and for rendering Guardian-verified citations in the future.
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

// =============================================================================
// Reference Matching Utilities
// =============================================================================

/** Normalize value for fuzzy matching (remove commas, normalize whitespace) */
const normalizeValue = (value: string): string => 
  value.toLowerCase().replace(/,/g, '').replace(/\s+/g, ' ').trim()

/** Create lookup key from citation parts */
const citationKey = (label: string, value: string, source: string): string => 
  `${label.toLowerCase()}|${normalizeValue(value)}|${source.toLowerCase()}`

/** Build lookup map from references array */
const buildReferenceLookup = (
  references: DataReference[]
): Map<string, DataReference> => {
  const lookup = new Map<string, DataReference>()
  for (const ref of references) {
    const key = citationKey(ref.label, ref.value, ref.source)
    lookup.set(key, ref)
  }
  return lookup
}

/** Find matching reference for a citation */
const findReference = (
  lookup: Map<string, DataReference>,
  label: string,
  value: string,
  source: string,
): DataReference | undefined => {
  return lookup.get(citationKey(label, value, source))
}

// =============================================================================
// Citation Parser
// =============================================================================

interface ParseCitationsOptions {
  references?: DataReference[]
  onCitationClick?: (refId: number) => void
}

/**
 * Parse all citation formats from text
 * Patterns:
 * - Vestry 3-part: [[label:value:source]] e.g. [[Assets:HKD 3.48M:quant]]
 *   ONLY matches when source is quant/calc/scout (case-insensitive)
 * - x.ai with URL: [[N]](url) e.g. [[1]](https://example.com)
 * - Bare citation: [N] e.g. [1], [41] (standalone reference number)
 * 
 * Note: Grok XML citations are pre-processed to [N] format in Markdown.tsx
 */
export const parseCitations = (
  text: string, 
  options: ParseCitationsOptions = {}
): React.ReactNode => {
  const { references = [], onCitationClick } = options
  const lookup = buildReferenceLookup(references)
  // Combined pattern to match valid formats only
  // 1. Three-part with valid source: [[label:value:quant|calc|scout]]
  // 2. x.ai with URL: [[N]](url)
  // 3. Bare citation: [N] (not inside [[ ]] and not followed by ()
  const combinedRegex = /\[\[([^:\]]+):([^:\]]+):(quant|calc|scout)\]\]|\[\[(\d+)\]\]\(([^)]+)\)|(?<!\[)\[(\d+)\](?!\()/gi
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
      
      // Try to find matching reference for provenance tracking
      const ref = findReference(lookup, label, value, source)

      if (ref) {
        // Matched - show with ref number and click handler
        parts.push(
          <mark
            key={`vestry3-${match.index}`}
            className={cn(
              'px-1 py-0.5 mx-0.5 rounded-sm font-semibold select-none',
              style,
              onCitationClick && 'cursor-pointer hover:ring-2 ring-zinc-200'
            )}
            onClick={onCitationClick ? () => onCitationClick(ref.id) : undefined}
            title={`${label} [${ref.id}]`}
          >
            {value}
            <sup className="text-[9px] ml-0.5 text-zinc-400">[{ref.id}]</sup>
          </mark>
        )
      } else {
        // No match - render normally (backward compatible)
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
      }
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
    }

    lastIndex = match.index + match[0].length
  }

  // Add remaining text
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex))
  }

  return parts.length > 0 ? parts : text
}

// =============================================================================
// Verification Annotation Engine
// =============================================================================

interface AnnotatedSegment {
  text: string
  isClaim: boolean
  claimIndex: number
  claim?: VerifiedClaim
}

/**
 * Annotate text with verified claims by wrapping matched substrings with <mark>.
 * Scans left-to-right, resolves overlapping matches by earliest-start/longest-match.
 */
function annotateVerifiedClaims(
  text: string,
  claims: VerifiedClaim[],
  revealed: boolean,
): React.ReactNode[] {
  if (!claims.length) return [text]

  // Find all claim.text occurrences in the text
  type Match = { start: number; end: number; claimIndex: number; claim: VerifiedClaim }
  const matches: Match[] = []

  for (let ci = 0; ci < claims.length; ci++) {
    const claim = claims[ci]
    if (!claim.text) continue
    let searchFrom = 0
    // Find all occurrences of claim.text in text (case-insensitive)
    const lowerText = text.toLowerCase()
    const lowerClaim = claim.text.toLowerCase()
    while (searchFrom < text.length) {
      const idx = lowerText.indexOf(lowerClaim, searchFrom)
      if (idx === -1) break
      matches.push({ start: idx, end: idx + claim.text.length, claimIndex: ci, claim })
      searchFrom = idx + 1
    }
  }

  if (!matches.length) return [text]

  // Sort by position (leftmost first), then by length (longest first for ties)
  matches.sort((a, b) => a.start - b.start || (b.end - b.start) - (a.end - a.start))

  // Build non-overlapping segments (greedy left-to-right)
  const segments: AnnotatedSegment[] = []
  let cursor = 0

  for (const m of matches) {
    if (m.start < cursor) continue // Skip overlapping match
    if (m.start > cursor) {
      segments.push({ text: text.slice(cursor, m.start), isClaim: false, claimIndex: -1 })
    }
    segments.push({
      text: text.slice(m.start, m.end),
      isClaim: true,
      claimIndex: m.claimIndex,
      claim: m.claim,
    })
    cursor = m.end
  }

  if (cursor < text.length) {
    segments.push({ text: text.slice(cursor), isClaim: false, claimIndex: -1 })
  }

  return segments.map((seg, i) =>
    seg.isClaim ? (
      <mark
        key={`vc-${i}`}
        className={`verified-claim ${revealed ? 'revealed' : ''}`}
        data-source={seg.claim!.source}
        style={{ '--claim-index': seg.claimIndex } as CSSProperties}
        title={seg.claim!.tooltip}
      >
        {seg.text}
      </mark>
    ) : (
      <React.Fragment key={`vt-${i}`}>{seg.text}</React.Fragment>
    ),
  )
}

// =============================================================================
// CitationText Component
// =============================================================================

interface CitationTextProps {
  children: React.ReactNode
  /** Data references for citation provenance matching */
  references?: DataReference[]
  /** Callback when user clicks a matched citation (scroll to reference list) */
  onCitationClick?: (refId: number) => void
  /** Enables legacy citation parsing for markdown compatibility surfaces */
  compatibilityMode?: boolean
  /** Verified claims from Guardian for number annotation */
  verifiedClaims?: VerifiedClaim[]
  /** Whether claim annotations are revealed (staggered animation) */
  claimsRevealed?: boolean
}

/**
 * Custom text renderer that handles inline citations with reference matching.
 * 
 * When references are provided, citations matching by (label, value, source) tuple
 * will display a superscript reference number [N] that can be clicked to scroll
 * to the reference list.
 */
export const CitationText: React.FC<CitationTextProps> = ({ 
  children,
  references = [],
  onCitationClick,
  compatibilityMode = false,
  verifiedClaims,
  claimsRevealed = false,
}) => {
  const options = useMemo(() => ({ references, onCitationClick }), [references, onCitationClick])
  const hasClaims = verifiedClaims && verifiedClaims.length > 0

  /**
   * Two-pass pipeline:
   * 1. parseCitations() → resolves [[citations]] and [N] references (compat mode)
   * 2. annotateVerifiedClaims() → wraps verified numbers with <mark>
   * 
   * Pass 2 only runs on plain-text segments left by pass 1.
   */
  const processText = (text: string): React.ReactNode => {
    const citationResult = compatibilityMode ? parseCitations(text, options) : text

    if (!hasClaims) return citationResult

    // If parseCitations returned a flat string (no citations found), annotate directly
    if (typeof citationResult === 'string') {
      return <>{annotateVerifiedClaims(citationResult, verifiedClaims!, claimsRevealed)}</>
    }

    // If it returned an array, annotate only string segments (preserve citation elements)
    if (Array.isArray(citationResult)) {
      return (
        <>
          {citationResult.map((part, i) =>
            typeof part === 'string' ? (
              <React.Fragment key={`ap-${i}`}>
                {annotateVerifiedClaims(part, verifiedClaims!, claimsRevealed)}
              </React.Fragment>
            ) : (
              <React.Fragment key={`ap-${i}`}>{part}</React.Fragment>
            ),
          )}
        </>
      )
    }

    return citationResult
  }

  if (typeof children === 'string') {
    return <>{processText(children)}</>
  }
  
  // Handle array of children (React.Children)
  if (Array.isArray(children)) {
    return (
      <>
        {children.map((child, i) => 
          typeof child === 'string' ? (
            <React.Fragment key={i}>{processText(child)}</React.Fragment>
          ) : (
            <React.Fragment key={i}>{child}</React.Fragment>
          )
        )}
      </>
    )
  }

  return <>{children}</>
}

// Re-export DataReference type for consumers
export type { DataReference }

