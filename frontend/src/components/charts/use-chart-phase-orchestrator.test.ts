import { useLayoutEffect } from 'react'
import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { useChartPhaseOrchestrator } from './use-chart-phase-orchestrator'

afterEach(() => vi.useRealTimers())
it('restarts exactly once for a new range even during reveal, and ignores ordinary renders', () => {
  vi.useFakeTimers()
  const data = [{ date: new Date(), balance: 100 }]
  const { result, rerender } = renderHook(({ signature }) => useChartPhaseOrchestrator({
    chartStatus: 'ready', targetData: data, skeletonData: data,
    animationDuration: 1100, yDomainTweenDuration: 500, revealSignature: signature,
  }), { initialProps: { signature: '30d' } })
  expect(result.current.revealEpoch).toBe(1)
  act(() => vi.advanceTimersByTime(400))
  rerender({ signature: 'mtd' })
  expect(result.current.revealEpoch).toBe(2)
  rerender({ signature: 'mtd' })
  expect(result.current.revealEpoch).toBe(2)
  act(() => vi.advanceTimersByTime(800))
  expect(result.current.chartPhase).toBe('revealing')
  act(() => result.current.notifyRevealComplete())
  expect(result.current.chartPhase).toBe('ready')
  expect(result.current.revealEpoch).toBe(2)
})

it('commits a new replay identity with the revealing phase, never one render later', () => {
  vi.useFakeTimers()
  const frames: { phase: string; epoch: number }[] = []
  const data: Record<string, unknown>[] = []
  const { result, rerender } = renderHook(({ signature }) => {
    const state = useChartPhaseOrchestrator({
      chartStatus: 'ready', targetData: data, skeletonData: data,
      animationDuration: 1100, yDomainTweenDuration: 500, revealSignature: signature,
    })
    frames.push({ phase: state.chartPhase, epoch: state.revealEpoch })
    return state
  }, { initialProps: { signature: '30d' } })
  expect(new Set(frames.filter(frame => frame.phase === 'revealing').map(frame => frame.epoch))).toEqual(new Set([1]))
  act(() => result.current.notifyRevealComplete())
  frames.length = 0
  rerender({ signature: 'ytd' })
  expect(new Set(frames.filter(frame => frame.phase === 'revealing').map(frame => frame.epoch))).toEqual(new Set([2]))
})


it('never commits new range data in the previous completed reveal phase', () => {
  const frames: string[] = []
  const data: Record<string, unknown>[] = []
  const { result, rerender } = renderHook(({ signature }) => {
    const state = useChartPhaseOrchestrator({
      chartStatus: 'ready', targetData: data, skeletonData: data,
      animationDuration: 1100, yDomainTweenDuration: 500, revealSignature: signature,
    })
    useLayoutEffect(() => { frames.push(state.chartPhase) })
    return state
  }, { initialProps: { signature: '30d' } })
  act(() => result.current.notifyRevealComplete())
  expect(result.current.chartPhase).toBe('ready')
  frames.length = 0
  rerender({ signature: 'last_month' })
  expect(frames.length).toBeGreaterThan(0)
  expect(frames.every(phase => phase === 'revealing')).toBe(true)
})
