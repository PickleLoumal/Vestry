import {act, render, screen} from '@testing-library/react'
import {afterEach, expect, it, vi} from 'vitest'
import {CommandActivitySummary, commandElapsedLabel} from '../CommandActivitySummary'

afterEach(() => vi.useRealTimers())
it('uses execution timestamps, ticks locally, then freezes at the final process duration', () => {
  vi.useFakeTimers()
  vi.setSystemTime(10000)
  const {rerender,unmount} = render(<CommandActivitySummary command="python3 report.py" status="running" startedAtMs={6000} expanded={false}/>)
  expect(screen.getByText('Running command for 4s')).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(1000))
  expect(screen.getByText('Running command for 5s')).toBeInTheDocument()
  rerender(<CommandActivitySummary command="python3 report.py" status="succeeded" startedAtMs={6000} durationMs={5250} expanded={false}/>)
  expect(screen.getByText('Ran python3 report.py in 5s')).toBeInTheDocument()
  expect(vi.getTimerCount()).toBe(0)
  act(() => vi.advanceTimersByTime(20000))
  expect(screen.getByText('Ran python3 report.py in 5s')).toBeInTheDocument()
  unmount()
  expect(vi.getTimerCount()).toBe(0)
})
it('matches recovered elapsed rounding and unit boundaries', () => {
  expect(commandElapsedLabel(999)).toBeNull()
  expect(commandElapsedLabel(1000)).toBe('1s')
  expect(commandElapsedLabel(60000)).toBe('1m 0s')
  expect(commandElapsedLabel(3661000)).toBe('1h 1m 1s')
})
