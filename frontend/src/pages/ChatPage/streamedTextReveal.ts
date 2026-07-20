import type { AnalysisPart } from '@/shared/api/streaming'
import { animate, useMotionValue, useReducedMotion } from 'framer-motion'
import { useEffect, useMemo, useState } from 'react'

/**
 * Client-side pacing for the final answer text. The backend buffers answer
 * chunks and bursts them right before `run_completed`, so without pacing the
 * whole narrative appears at once. This module animates a visible-character
 * cursor toward the streamed total so text flows in progressively.
 */

/** Reveal rate in characters per second (CJK-friendly; feels like fast typing). */
const REVEAL_CHARS_PER_SECOND = 350
const MIN_REVEAL_DURATION_S = 0.25
const MAX_REVEAL_DURATION_S = 1.8

/** Approximate rendered width of an inline fact pill, in character units. */
const REF_PART_REVEAL_COST = 6
const BLOCK_PART_REVEAL_COST = 1

/**
 * Total reveal units for a parts document. Text costs its length; inline fact
 * refs cost a pill's worth; block refs (artifact/proposal) cost one unit.
 */
export const countAnalysisPartChars = (parts: AnalysisPart[]): number => {
  let total = 0
  for (const part of parts) {
    if (part.type === 'text') {
      total += part.text.length
    } else if (part.type === 'ref') {
      total += REF_PART_REVEAL_COST
    } else {
      total += BLOCK_PART_REVEAL_COST
    }
  }
  return total
}

/**
 * Streamed text may contain inline `{{FACT:...}}` / `｛｛FACT:...｝｝` tokens.
 * If the reveal cursor lands inside an unclosed token, cut before it so the
 * raw token text never flashes on screen.
 */
export const trimUnclosedFactToken = (text: string): string => {
  const trimmed = text.replace(/[{｛]$/, '')
  const openIndex = Math.max(trimmed.lastIndexOf('{{'), trimmed.lastIndexOf('｛｛'))
  if (openIndex === -1) {
    return trimmed
  }
  const tail = trimmed.slice(openIndex)
  if (tail.includes('}}') || tail.includes('｝｝')) {
    return trimmed
  }
  return trimmed.slice(0, openIndex)
}

/** Slice plain markdown content to the visible cursor, token-safe. */
export const sliceStreamedText = (text: string, visibleChars: number): string => {
  if (visibleChars >= text.length) {
    return text
  }
  if (visibleChars <= 0) {
    return ''
  }
  return trimUnclosedFactToken(text.slice(0, visibleChars))
}

/**
 * Slice a parts document to the visible cursor. Non-text parts are atomic:
 * they appear only once fully covered, so fact pills and inline artifacts
 * never render half-revealed.
 */
export const sliceAnalysisParts = (
  parts: AnalysisPart[],
  visibleChars: number
): AnalysisPart[] => {
  if (visibleChars >= countAnalysisPartChars(parts)) {
    return parts
  }
  const visible: AnalysisPart[] = []
  let budget = Math.max(0, visibleChars)
  for (const part of parts) {
    if (budget <= 0) {
      break
    }
    if (part.type === 'text') {
      if (part.text.length <= budget) {
        visible.push(part)
        budget -= part.text.length
      } else {
        const sliced = trimUnclosedFactToken(part.text.slice(0, budget))
        if (sliced.length > 0) {
          visible.push({ type: 'text', text: sliced })
        }
        break
      }
    } else {
      const cost = part.type === 'ref' ? REF_PART_REVEAL_COST : BLOCK_PART_REVEAL_COST
      if (cost > budget) {
        break
      }
      visible.push(part)
      budget -= cost
    }
  }
  return visible
}

/**
 * Animate a visible-character count toward `target`.
 *
 * `revealFromStart` is latched at mount: live-streaming messages start the
 * cursor at zero so even the first burst chunk flows in, while fully hydrated
 * history messages start at the target and render instantly. Shrinking
 * targets (regenerate/reset) jump instantly. Honors `prefers-reduced-motion`
 * by revealing immediately.
 */
export const useAnimatedRevealCount = (target: number, revealFromStart: boolean): number => {
  // useMotionValue/useState only read their argument on first render, which
  // provides the mount-time latch.
  const motionCount = useMotionValue(revealFromStart ? 0 : target)
  const [visibleCount, setVisibleCount] = useState(revealFromStart ? 0 : target)
  const prefersReducedMotion = useReducedMotion()

  useEffect(() => {
    if (prefersReducedMotion || target < motionCount.get()) {
      motionCount.jump(target)
      setVisibleCount(target)
      return
    }
    const remaining = target - motionCount.get()
    if (remaining <= 0) {
      setVisibleCount(target)
      return
    }
    const controls = animate(motionCount, target, {
      duration: Math.min(
        MAX_REVEAL_DURATION_S,
        Math.max(MIN_REVEAL_DURATION_S, remaining / REVEAL_CHARS_PER_SECOND)
      ),
      ease: 'easeOut',
      onUpdate: (latest) => setVisibleCount(Math.floor(latest)),
    })
    return () => controls.stop()
  }, [target, prefersReducedMotion, motionCount])

  return Math.min(visibleCount, target)
}

export interface StreamedNarrativeReveal {
  /** Parts document clipped to the animated cursor. */
  visibleParts: AnalysisPart[]
  /** Fallback markdown content clipped to the animated cursor. */
  visibleContent: string
  /** True once every streamed character is on screen. */
  revealComplete: boolean
}

/**
 * One hook for both narrative render paths (structured parts + markdown
 * fallback), sharing a single animated cursor per message body.
 *
 * `isStreaming` is only read on mount: a message that mounts mid-stream
 * reveals from zero, while hydrated history renders instantly.
 */
export const useStreamedNarrativeReveal = (
  parts: AnalysisPart[],
  content: string,
  hasStructuredNarrative: boolean,
  isStreaming: boolean
): StreamedNarrativeReveal => {
  const [revealFromStart] = useState(isStreaming)
  const target = useMemo(
    () => (hasStructuredNarrative ? countAnalysisPartChars(parts) : content.length),
    [parts, content, hasStructuredNarrative]
  )
  const visibleChars = useAnimatedRevealCount(target, revealFromStart)
  const revealComplete = visibleChars >= target

  const visibleParts = useMemo(
    () =>
      !hasStructuredNarrative || revealComplete ? parts : sliceAnalysisParts(parts, visibleChars),
    [parts, visibleChars, revealComplete, hasStructuredNarrative]
  )
  const visibleContent = useMemo(
    () =>
      hasStructuredNarrative || revealComplete ? content : sliceStreamedText(content, visibleChars),
    [content, visibleChars, revealComplete, hasStructuredNarrative]
  )

  return { visibleParts, visibleContent, revealComplete }
}
