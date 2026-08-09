import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

let shimmerMountCount = 0

vi.mock('framer-motion', () => {
  const cache = new Map<string, ({ children, ...props }: { children?: ReactNode }) => JSX.Element>()
  const motion = new Proxy(
    {},
    {
      get: (_target, prop) => {
        const key = String(prop)
        if (!cache.has(key)) {
          cache.set(key, ({ children, ...props }: { children?: ReactNode }) => (
            <div {...props}>{children}</div>
          ))
        }
        return cache.get(key)
      },
    }
  )

  return {
    motion,
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
    useReducedMotion: () => true,
  }
})

vi.mock('@/components/ai-elements/shimmer', async () => {
  const React = await import('react')
  return {
    Shimmer: ({ children, className }: { children: string; className?: string }) => {
      React.useEffect(() => {
        shimmerMountCount += 1
      }, [])
      return (
        <span className={className} data-testid="thinking-shimmer">
          {children}
        </span>
      )
    },
  }
})

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ reportingCurrency: 'HKD' }),
}))

import { ChatScrollLayoutProvider } from '../ChatScrollLayoutContext'
import { ThinkingBlock, ToolActivityRow } from '../ThinkingBlock'
import { ThinkingTimelineRow } from '../ThinkingTimelineRow'

describe('ThinkingBlock', () => {
  it('keeps interrupted partial reasoning visible but inactive', () => {
    const { container } = render(
      <ThinkingTimelineRow
        item={{
          kind: 'thinking',
          itemId: 'thinking-interrupted',
          text: 'Preserved thought',
          completedAtMs: null,
          durationMs: 1_200,
        }}
      />
    )

    expect(screen.getByText('Thinking')).toBeInTheDocument()
    expect(screen.queryByText(/cancelled|interrupted/i)).not.toBeInTheDocument()
    expect(container.querySelector('[data-thinking-active="false"]')).not.toBeNull()
    expect(container.querySelector('[data-shimmer]')).toBeNull()
  })

  it('follows streaming thought text internally until the user scrolls away', () => {
    const initialItem = {
      kind: 'thinking' as const,
      itemId: 'thinking-scroll',
      text: 'First line',
      completedAtMs: null,
    }
    const { container, rerender } = render(<ThinkingTimelineRow item={initialItem} isActive />)
    const scrollContainer = container.querySelector<HTMLDivElement>(
      '[data-thinking-scroll-container]'
    )
    expect(scrollContainer).not.toBeNull()
    if (!scrollContainer) return

    let scrollHeight = 500
    Object.defineProperty(scrollContainer, 'scrollHeight', {
      configurable: true,
      get: () => scrollHeight,
    })
    Object.defineProperty(scrollContainer, 'clientHeight', {
      configurable: true,
      value: 200,
    })
    Object.defineProperty(scrollContainer, 'scrollTop', {
      configurable: true,
      writable: true,
      value: 0,
    })

    rerender(
      <ThinkingTimelineRow item={{ ...initialItem, text: 'First line\nSecond line' }} isActive />
    )
    expect(scrollContainer.scrollTop).toBe(300)

    fireEvent.wheel(scrollContainer)
    scrollContainer.scrollTop = 100
    fireEvent.scroll(scrollContainer)
    scrollHeight = 700
    rerender(
      <ThinkingTimelineRow
        item={{ ...initialItem, text: 'First line\nSecond line\nThird line' }}
        isActive
      />
    )
    expect(scrollContainer.scrollTop).toBe(100)

    fireEvent.wheel(scrollContainer)
    scrollContainer.scrollTop = 500
    fireEvent.scroll(scrollContainer)
    scrollHeight = 800
    rerender(
      <ThinkingTimelineRow
        item={{ ...initialItem, text: 'First line\nSecond line\nThird line\nFourth line' }}
        isActive
      />
    )
    expect(scrollContainer.scrollTop).toBe(600)
  })

  it('expands a resolved question row into read-only question and stable-id answer details', async () => {
    const user = userEvent.setup()

    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asked 1 question',
          metadata: {
            tool: 'ask_user_question',
            call_id: 'call-question-1',
            arguments: {
              questions: [
                {
                  question_id: 'question-account',
                  header: 'Account',
                  question: 'Which account?',
                  multiSelect: false,
                  options: [
                    { label: 'Checking', description: 'Daily spending' },
                    { label: 'Savings', description: 'Cash reserve' },
                  ],
                },
              ],
              answers: {
                'question-account': 'Savings',
                'Which account?': 'Checking',
              },
            },
          },
        }}
      />
    )

    const disclosure = screen.getByRole('button', { name: /Asked 1 question/ })
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Which account?')).not.toBeInTheDocument()

    await user.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Which account?')).toBeVisible()
    expect(screen.getByText('Savings')).toBeVisible()
    expect(screen.queryByText('Checking')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button')).toEqual([disclosure])
  })

  it('expands a legacy resolved question whose answer is keyed only by question text', async () => {
    const user = userEvent.setup()

    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asked 1 question',
          metadata: {
            tool: 'ask_user_question',
            call_id: 'call-question-legacy',
            arguments: {
              questions: [
                {
                  header: 'Account',
                  question: 'Which legacy account?',
                  multiSelect: false,
                  options: [
                    { label: 'Checking', description: 'Daily spending' },
                    { label: 'Savings', description: 'Cash reserve' },
                  ],
                },
              ],
              answers: {
                'Which legacy account?': 'Checking',
              },
            },
          },
        }}
      />
    )

    const disclosure = screen.getByRole('button', { name: /Asked 1 question/ })
    expect(disclosure).toHaveAttribute('aria-expanded', 'false')

    await user.click(disclosure)

    expect(disclosure).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Which legacy account?')).toBeVisible()
    expect(screen.getByText('Checking')).toBeVisible()
  })

  it('collapses completed thinking by default and toggles the preview from the summary button', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()

    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <ThinkingBlock
          steps={[
            {
              type: 'log',
              agent: 'orchestrator',
              action: 'Analysis complete',
              timestamp: 1,
              elapsed_ms: 1000,
              metadata: {},
            },
          ]}
          startTime={0}
          isComplete
        />
      </ChatScrollLayoutProvider>
    )

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Worked for 1s/ }))

    expect(screen.getByRole('region', { name: 'Work timeline' })).toBeInTheDocument()
    expect(beginLayoutChange).toHaveBeenCalledTimes(1)
    expect(finishLayoutChange).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: /Worked for 1s/ }))

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(beginLayoutChange).toHaveBeenCalledTimes(2)
    expect(finishLayoutChange).toHaveBeenCalledTimes(2)
  })

  it('automatically collapses an expanded work block when it becomes complete', () => {
    const activity = {
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Started model analysis',
      timestamp: 1,
      elapsed_ms: 1000,
      metadata: {},
    }
    const { rerender } = render(
      <ThinkingBlock steps={[activity]} startTime={0} isComplete={false} />
    )

    expect(screen.getByRole('region', { name: 'Work timeline' })).toBeInTheDocument()

    rerender(<ThinkingBlock steps={[activity]} startTime={0} isComplete />)

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Worked for 1s/ })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

  it('formats completed work duration as integer hours, minutes, and seconds', () => {
    render(<ThinkingBlock steps={[]} startTime={0} isComplete completedDurationMs={3_748_500} />)

    expect(screen.getByRole('button', { name: /Worked for 1h 2m 29s/ })).toBeInTheDocument()
    expect(screen.queryByText(/\d+\.\d+s/)).not.toBeInTheDocument()
  })

  it('collapses ordered work activity with the existing thinking preview', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[]}
        runTimeline={[
          {
            kind: 'tool',
            callId: 'call-1',
            toolName: 'quant_scan',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Completed quant_scan',
            },
          },
          {
            kind: 'activity',
            itemId: 'run-1:4:0',
            step: {
              type: 'log',
              agent: 'guardian',
              action: 'Verification passed',
            },
          },
        ]}
        messageScopeId="message-42"
        startTime={0}
        isComplete
        completedDurationMs={2500}
      />
    )

    expect(screen.queryByText('quant_scan')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Worked for 3s/ }))

    const timelineRegion = screen.getByRole('region', { name: 'Work timeline' })
    const timeline = within(timelineRegion)
    const text = timelineRegion.textContent ?? ''
    expect(text.indexOf('quant_scan')).toBeLessThan(text.indexOf('Verification passed'))
    expect(timeline.getByText('quant_scan')).toBeInTheDocument()
    expect(timeline.getByText('Verification passed')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Worked for 3s/ }))

    expect(screen.queryByRole('region', { name: 'Work timeline' })).not.toBeInTheDocument()
  })

  it('does not lock to 0s when reasoning_delta elapsed_ms is persisted as 0 (missing on wire)', async () => {
    const user = userEvent.setup()
    render(
      <ThinkingBlock
        steps={[
          { type: 'reasoning_delta', text: 'Thinking…', timestamp: 1, elapsed_ms: 0 },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Analysis complete',
            timestamp: 2,
            elapsed_ms: 2500,
            metadata: {},
          },
        ]}
        startTime={0}
        isComplete
      />
    )

    await user.click(screen.getByRole('button', { name: /Worked for 3s/ }))
  })

  it('shows a live timer in the empty Working status', () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(new Date('2026-07-23T03:00:10.000Z'))
      const view = render(
        <ThinkingBlock
          steps={[]}
          startTime={new Date('2026-07-23T03:00:00.000Z').getTime()}
          isComplete={false}
        />
      )

      expect(screen.getByText('Working for 10s')).toBeInTheDocument()
      act(() => vi.advanceTimersByTime(2000))
      expect(screen.getByText('Working for 12s')).toBeInTheDocument()
      view.rerender(
        <ThinkingBlock
          steps={[]}
          startTime={new Date('2026-07-23T03:00:00.000Z').getTime()}
          isComplete
        />
      )
      expect(screen.getByRole('button', { name: /Worked for 12s/ })).toBeInTheDocument()
      expect(screen.queryByText('Thinking')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps a completed block expanded when collapse-on-complete is disabled', () => {
    render(
      <ThinkingBlock
        steps={[]}
        runTimeline={[
          {
            kind: 'activity',
            itemId: 'pending-context',
            step: {
              type: 'log',
              agent: 'orchestrator',
              action: 'Waiting for input',
            },
          },
        ]}
        startTime={0}
        isComplete
        collapseOnComplete={false}
      />
    )

    expect(screen.getByRole('button', { name: /Worked for 0s/ })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    expect(screen.getByText('Waiting for input')).toBeInTheDocument()
  })

  it('ignores reasoning text and retained reasoning deltas while keeping tool rows', () => {
    render(
      <ThinkingBlock
        steps={[
          { type: 'reasoning_delta', text: 'last chunk', timestamp: 2, elapsed_ms: 2000 },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed Skill',
            timestamp: 3,
            elapsed_ms: 2100,
            metadata: {
              tool: 'Skill',
              call_id: 'skill_1',
              display: {
                schema_version: 2,
                user_facing_name: 'pf finance manager',
                group: 'runtime',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'success',
                label: null,
                capability_kind: 'skill',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
        reasoningText="first chunk middle chunk last chunk"
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(screen.queryByText(/first chunk middle chunk last chunk/)).not.toBeInTheDocument()
    expect(screen.queryByText(/^last chunk$/)).not.toBeInTheDocument()
    expect(timeline.getByText('pf finance manager')).toBeInTheDocument()
  })

  it('keeps Working in the live header and structured labels in the timeline', () => {
    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling tool_search',
            timestamp: 1,
            elapsed_ms: 120,
            metadata: {
              tool: 'tool_search',
              display: {
                schema_version: 2,
                user_facing_name: 'Tool Search',
                group: 'runtime',
                collapse_kind: 'search',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'running',
                label: 'Searching the tool catalog',
                capability_kind: 'search',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(screen.getByRole('button', { name: /Working/ })).toBeInTheDocument()
    expect(timeline.getByText('Searching')).toBeInTheDocument()
    expect(timeline.getByText('Tool Search')).toBeInTheDocument()
    expect(timeline.getByText('the tool catalog')).toBeInTheDocument()
    expect(screen.queryByText('Calling tool_search')).not.toBeInTheDocument()
  })

  it('moves the shimmer to the latest tool and uses in-progress copy while the run is live', () => {
    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Matched 1 skill',
            timestamp: 1,
            elapsed_ms: 4,
            metadata: { skills: ['goal-builder'] },
          },
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Loaded 2 tools, read 1 book',
            timestamp: 2,
            elapsed_ms: 8,
            metadata: { status: 'running' },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getByText('Working for 0s')).not.toHaveAttribute(
      'data-testid',
      'thinking-shimmer'
    )
    expect(screen.getByTestId('thinking-shimmer')).toHaveTextContent('Loading')
    expect(screen.getByTestId('thinking-shimmer')).toHaveTextContent('Loading')
    expect(screen.getByText('2 tools, reading 1 book')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Work timeline' })).toHaveTextContent(
      'Matched 1 skill'
    )
  })

  it('moves the only shimmer from stale preparation to an empty streaming thought', () => {
    shimmerMountCount = 0
    render(
      <ThinkingBlock
        steps={[]}
        runTimeline={[
          {
            kind: 'work_activity',
            itemId: 'work:run-1:preparing',
            activityKey: 'preparing',
            status: 'started',
            durationMs: null,
            metadata: {},
          },
          {
            kind: 'thinking',
            itemId: 'thinking-1',
            text: '',
            completedAtMs: null,
          },
        ]}
        messageScopeId="message-latest-thinking"
        startTime={0}
        isComplete={false}
        renderRunItem={(item, context) => {
          if (item.kind === 'work_activity') {
            return (
              <ToolActivityRow
                isActive={context.isActive && item.status === 'started'}
                step={{
                  type: 'log',
                  agent: 'orchestrator',
                  action: 'Preparing your request',
                }}
              />
            )
          }
          if (item.kind === 'thinking') {
            return <ThinkingTimelineRow item={item} isActive={context.isActive} />
          }
          return null
        }}
      />
    )

    expect(screen.getByText('Preparing your request')).not.toHaveAttribute(
      'data-testid',
      'thinking-shimmer'
    )
    expect(screen.getAllByTestId('thinking-shimmer')).toHaveLength(1)
    expect(screen.getByTestId('thinking-shimmer')).toHaveTextContent('Thinking')
    expect(shimmerMountCount).toBe(1)
  })

  it('keeps asking count inline after the verb without a fixed verb column', () => {
    render(
      <ToolActivityRow
        isActive
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Asking 2 questions',
          metadata: { tool: 'ask_user_question', status: 'pending' },
        }}
      />
    )

    const asking = screen.getByText('Asking')
    const count = screen.getByText('2')
    expect(asking).not.toHaveClass('w-14')
    expect(asking).not.toHaveClass('w-20')
    expect(asking.parentElement).toHaveTextContent('Asking 2 questions')
    expect(count.parentElement).toBe(asking.parentElement?.children[1])
  })

  it('keeps one shimmer mounted on the active tool when its stage changes', () => {
    shimmerMountCount = 0
    const { rerender } = render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling bookkeeping_suggest_defaults',
            timestamp: 1,
            elapsed_ms: 120,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              display: {
                user_facing_name: 'Bookkeeping Suggest Defaults',
                group: 'proposal',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                state: 'running',
                label: 'Calling Bookkeeping Suggest Defaults',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    rerender(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed bookkeeping_suggest_defaults',
            timestamp: 2,
            elapsed_ms: 180,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              summary:
                'Ledger habit: 1/1 similar rows used account 汇丰One(3197); category 餐饮 (1 hits). Strong default.',
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getByRole('button', { name: /Working/ })).toBeInTheDocument()
    expect(shimmerMountCount).toBe(1)
  })

  it('renders bookkeeping matches in the expanded executed row', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed bookkeeping_suggest_defaults',
            timestamp: 2,
            elapsed_ms: 180,
            metadata: {
              tool: 'bookkeeping_suggest_defaults',
              bookkeeping_confidence: 'high',
              bookkeeping_match_count: 1,
              bookkeeping_overall_score: 0.91,
              bookkeeping_top_account_score: 0.93,
              bookkeeping_top_category_score: 0.9,
              bookkeeping_account_confidence: 'high',
              bookkeeping_category_confidence: 'high',
              bookkeeping_match_strategy: 'text_similarity',
              bookkeeping_candidate_source: 'recent_rows',
              bookkeeping_matched_terms: ['麦当劳', '晚餐'],
              bookkeeping_recent_matches: [
                {
                  description: '晚餐麦当劳',
                  amount: '58.00',
                  currency: 'HKD',
                  date: '2026-04-12',
                  source_account: '汇丰One(3197)',
                  category_path: '餐饮',
                },
              ],
              display: {
                schema_version: 2,
                user_facing_name: 'Transaction Match',
                group: 'proposal',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                hidden: false,
                state: 'success',
                label: 'Found a strong recent match on 汇丰One(3197)',
                capability_kind: 'analysis',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(
      screen.getAllByText('Found a strong recent match on 汇丰One(3197)').length
    ).toBeGreaterThan(0)
    await user.click(screen.getAllByRole('button')[1])

    expect(screen.getByText('晚餐麦当劳')).toBeInTheDocument()
    expect(screen.getByText('2026-04-12 · 汇丰One(3197) · 餐饮')).toBeInTheDocument()
    expect(screen.getByText('0.91')).toBeInTheDocument()
    expect(screen.getByText('recent rows / text similarity')).toBeInTheDocument()
    expect(screen.getByText('麦当劳, 晚餐')).toBeInTheDocument()
  })

  it('renders matched skill ids in the expanded skill-discovery row', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Matched 2 skills',
            timestamp: 2,
            elapsed_ms: 40,
            metadata: {
              source: 'skill',
              skills: ['inv-stock-eval', 'fact-citation', 'fs-dcf-model'],
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getByTestId('thinking-shimmer')).toHaveTextContent('Matching')
    expect(screen.getByTestId('thinking-shimmer')).not.toHaveClass('w-20')
    expect(screen.getByText('2').parentElement).toHaveTextContent('2 skills')
    await user.click(screen.getAllByRole('button')[1])

    expect(screen.getByText('Skills')).toBeInTheDocument()
    expect(screen.getByText('inv-stock-eval')).toBeInTheDocument()
    expect(screen.getByText('fs-dcf-model')).toBeInTheDocument()
    expect(screen.queryByText('fact-citation')).not.toBeInTheDocument()
  })

  it('renders quant expense data as a lightweight table', async () => {
    const user = userEvent.setup()

    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Completed quant_get_expenses',
            timestamp: 2,
            elapsed_ms: 81,
            metadata: {
              tool: 'quant_get_expenses',
              indicator_values: [
                {
                  indicator: 'Total Expense',
                  value: 14795.19,
                  currency: 'HKD',
                  metadata: {
                    period_start_date: '2026-06-01',
                    period_end_date: '2026-06-17',
                  },
                },
                {
                  indicator: 'Expense: 住房',
                  value: 5200,
                  currency: 'HKD',
                  group: 'expense_category',
                  metadata: {
                    period_start_date: '2026-06-01',
                    period_end_date: '2026-06-17',
                  },
                },
                {
                  indicator: 'Expense Share: 住房',
                  value: 35.14655776640922,
                  group: 'expense_share',
                  metadata: {
                    period_start_date: '2026-06-01',
                    period_end_date: '2026-06-17',
                  },
                },
                {
                  indicator: 'Expense: 身体 / 运动与健身',
                  value: 2469,
                  currency: 'HKD',
                  group: 'expense_category',
                  metadata: {
                    period_start_date: '2026-06-01',
                    period_end_date: '2026-06-17',
                  },
                },
                {
                  indicator: 'Expense Share: 身体 / 运动与健身',
                  value: 16.687856,
                  group: 'expense_share',
                  metadata: {
                    period_start_date: '2026-06-01',
                    period_end_date: '2026-06-17',
                  },
                },
              ],
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    await user.click(timeline.getByRole('button', { name: /Executing quant_get_expenses/ }))

    const tableElement = timeline.getByRole('table', { name: 'Expense breakdown' })
    expect(tableElement.parentElement).toHaveClass('w-full')
    expect(tableElement.parentElement).not.toHaveClass('max-w-2xl')

    const table = within(tableElement)
    expect(table.getAllByRole('rowheader').map((header) => header.textContent)).toEqual([
      '住房',
      '身体 / 运动与健身',
      'Total expense',
    ])
    expect(table.getByRole('rowheader', { name: 'Total expense' })).toBeInTheDocument()
    expect(table.getByText('14,795.19')).toBeInTheDocument()
    const currencyTokens = table.getAllByText('HKD')
    expect(currencyTokens.length).toBeGreaterThanOrEqual(3)
    expect(currencyTokens[0]).toHaveClass('text-[0.78em]')
    expect(table.getByText('100%')).toBeInTheDocument()
    expect(table.getByRole('columnheader', { name: 'Category' })).toBeInTheDocument()
    expect(table.getByRole('columnheader', { name: 'Date range' })).toBeInTheDocument()
    expect(table.getByRole('columnheader', { name: 'Amount' })).toBeInTheDocument()
    expect(table.getByRole('columnheader', { name: 'Share' })).toBeInTheDocument()
    expect(table.getAllByText('2026-06-01 to 2026-06-17').length).toBeGreaterThan(0)
    expect(table.getByRole('rowheader', { name: '住房' })).toBeInTheDocument()
    expect(table.getByText('5,200')).toBeInTheDocument()
    expect(table.getByText('35.1%')).toBeInTheDocument()
    expect(table.getByRole('rowheader', { name: '身体 / 运动与健身' })).toBeInTheDocument()
    expect(table.getByText('16.7%')).toBeInTheDocument()
    expect(timeline.queryByText(/Expense Share: 住房/)).not.toBeInTheDocument()
  })

  it('renders visible Skill loads as their own Learned rows and hides fact-citation', () => {
    const skillResultStep = (callId: string, friendlyName: string, timestamp: number) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Completed Skill',
      timestamp,
      elapsed_ms: 50,
      metadata: {
        tool: 'Skill',
        call_id: callId,
        display: {
          schema_version: 2,
          user_facing_name: friendlyName,
          group: 'runtime',
          collapse_kind: 'skill',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden:
            friendlyName === 'fact citation & ref markers' ||
            friendlyName === 'hidden internal skill',
          state: 'success',
          label: null,
          capability_kind: 'skill',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(
      <ThinkingBlock
        steps={[
          skillResultStep('call_1', 'fact citation & ref markers', 1),
          skillResultStep('call_2', 'pf finance manager', 2),
          skillResultStep('call_3', 'hidden internal skill', 3),
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(timeline.queryByText('fact citation & ref markers')).not.toBeInTheDocument()
    expect(timeline.queryByText('hidden internal skill')).not.toBeInTheDocument()
    expect(timeline.getAllByText('pf finance manager').length).toBeGreaterThan(0)
  })

  it('chooses row verbs from capability metadata instead of the internal tool name', () => {
    const completedStep = (
      callId: string,
      toolName: string,
      friendlyName: string,
      capability: 'skill' | 'read'
    ) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: `Completed ${toolName}`,
      metadata: {
        tool: toolName,
        call_id: callId,
        display: {
          schema_version: 2,
          user_facing_name: friendlyName,
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden: false,
          state: 'success',
          label: null,
          capability_kind: capability,
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(
      <ThinkingBlock
        steps={[
          completedStep('read-call', 'Skill', 'Ledger book', 'read'),
          completedStep('skill-call', 'ledger_recent_spending_read', 'finance-manager', 'skill'),
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    const readRow = timeline.getByText('Ledger book').parentElement?.parentElement
    const skillRow = timeline.getByText('finance-manager').parentElement?.parentElement
    expect(readRow?.firstElementChild).toHaveTextContent('Read')
    expect(skillRow?.firstElementChild).toHaveTextContent('Learning')
  })

  it('keeps run cost in the collapsed work title without showing it inline', () => {
    render(
      <ThinkingBlock
        steps={[
          {
            type: 'log',
            agent: 'orchestrator',
            action: 'Calling quant_get_balance',
            timestamp: 1,
            elapsed_ms: 50,
            metadata: { tool: 'quant_get_balance' },
          },
        ]}
        startTime={0}
        isComplete={true}
        completedDurationMs={1200}
        usage={{ input_tokens: 17_530, output_tokens: 16, reasoning_tokens: 340 }}
        pricingModelId="gemini-3.5-flash"
      />
    )

    const header = screen.getByTitle(/Estimated synthesis cost \(gemini-3.5-flash\)/)
    expect(header).toHaveTextContent('Worked for 1s')
    expect(header.closest('[data-thinking-panel]')).toHaveClass('vestry-chat-working')
    expect(header).not.toHaveTextContent(/~\$0\.03/)
    expect(header).toHaveAttribute('title', expect.stringMatching(/17,530 input/))
  })

  it('still dedupes duplicate rows for the same tool invocation (same call_id)', () => {
    const step = (timestamp: number) => ({
      type: 'log' as const,
      agent: 'orchestrator',
      action: 'Completed Skill',
      timestamp,
      elapsed_ms: 50,
      metadata: {
        tool: 'Skill',
        call_id: 'call_1',
        display: {
          schema_version: 2,
          user_facing_name: 'pf finance manager',
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          hidden: false,
          state: 'success',
          label: null,
          capability_kind: 'skill',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
      },
    })

    render(<ThinkingBlock steps={[step(1), step(2)]} startTime={0} isComplete={false} />)

    const timeline = within(screen.getByRole('region', { name: 'Work timeline' }))
    expect(timeline.getAllByText('pf finance manager')).toHaveLength(1)
  })
})
