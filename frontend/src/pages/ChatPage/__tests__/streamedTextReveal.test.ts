import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { AnalysisPart } from '@/shared/api/streaming'
import {
  countAnalysisPartChars,
  sliceAnalysisParts,
  sliceStreamedText,
  trimUnclosedFactToken,
  useStreamedNarrativeReveal,
} from '../streamedTextReveal'

const parts: AnalysisPart[] = [
  { type: 'text', text: 'Runway is ' },
  { type: 'ref', fact_id: 'fact-1' },
  { type: 'text', text: ' and stable.' },
  { type: 'artifact_ref', artifact_id: 'artifact-1' },
]

describe('countAnalysisPartChars', () => {
  it('counts text length plus fixed costs for ref and block parts', () => {
    // 10 text + 6 ref + 12 text + 1 artifact
    expect(countAnalysisPartChars(parts)).toBe(29)
    expect(countAnalysisPartChars([])).toBe(0)
  })
})

describe('sliceAnalysisParts', () => {
  it('returns the original array once the cursor covers everything', () => {
    expect(sliceAnalysisParts(parts, 29)).toBe(parts)
    expect(sliceAnalysisParts(parts, 999)).toBe(parts)
  })

  it('slices a text part mid-way', () => {
    expect(sliceAnalysisParts(parts, 6)).toEqual([{ type: 'text', text: 'Runway' }])
  })

  it('keeps non-text parts atomic: hidden until fully covered', () => {
    // Cursor inside the ref's cost window (10 < 12 < 16) → ref not shown yet.
    expect(sliceAnalysisParts(parts, 12)).toEqual([{ type: 'text', text: 'Runway is ' }])
    expect(sliceAnalysisParts(parts, 16)).toEqual([
      { type: 'text', text: 'Runway is ' },
      { type: 'ref', fact_id: 'fact-1' },
    ])
  })

  it('returns nothing for a zero or negative cursor', () => {
    expect(sliceAnalysisParts(parts, 0)).toEqual([])
    expect(sliceAnalysisParts(parts, -5)).toEqual([])
  })
})

describe('trimUnclosedFactToken / sliceStreamedText', () => {
  it('cuts before an unclosed FACT token so raw tokens never flash', () => {
    expect(trimUnclosedFactToken('Runway {{FACT:q_00')).toBe('Runway ')
    expect(trimUnclosedFactToken('Runway ｛｛FACT:q')).toBe('Runway ')
    expect(trimUnclosedFactToken('Runway {')).toBe('Runway ')
  })

  it('keeps closed tokens intact', () => {
    expect(trimUnclosedFactToken('Runway {{FACT:q_001}} ok')).toBe('Runway {{FACT:q_001}} ok')
  })

  it('slices plain content to the cursor', () => {
    expect(sliceStreamedText('Analysis complete.', 8)).toBe('Analysis')
    expect(sliceStreamedText('Analysis complete.', 999)).toBe('Analysis complete.')
    expect(sliceStreamedText('Analysis complete.', 0)).toBe('')
  })
})

describe('useStreamedNarrativeReveal', () => {
  it('renders hydrated history instantly (no reveal animation)', () => {
    const { result } = renderHook(() =>
      useStreamedNarrativeReveal(parts, 'Structured answer', true, false)
    )
    expect(result.current.visibleParts).toBe(parts)
    expect(result.current.revealComplete).toBe(true)
  })

  it('starts empty for a streaming message and reveals over time', async () => {
    const { result } = renderHook(() =>
      useStreamedNarrativeReveal([{ type: 'text', text: 'Runway is stable.' }], '', true, true)
    )
    expect(result.current.revealComplete).toBe(false)

    await waitFor(
      () => {
        expect(result.current.revealComplete).toBe(true)
      },
      { timeout: 3000 }
    )
    expect(result.current.visibleParts).toEqual([{ type: 'text', text: 'Runway is stable.' }])
  })

  it('paces fallback markdown content the same way', async () => {
    const { result } = renderHook(() =>
      useStreamedNarrativeReveal([], 'Analysis complete.', false, true)
    )
    expect(result.current.visibleContent).toBe('')

    await waitFor(
      () => {
        expect(result.current.visibleContent).toBe('Analysis complete.')
      },
      { timeout: 3000 }
    )
  })
})
