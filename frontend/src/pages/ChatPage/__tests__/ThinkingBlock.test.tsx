import { render, screen, within } from '@testing-library/react'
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
    Shimmer: ({ children }: { children: string }) => {
      React.useEffect(() => {
        shimmerMountCount += 1
      }, [])
      return <span>{children}</span>
    },
  }
})

import { ThinkingBlock } from '../ThinkingBlock'

describe('ThinkingBlock', () => {
  it('collapses completed thinking by default and toggles the preview from the summary button', async () => {
    const user = userEvent.setup()

    render(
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
        reasoningText="**Facts** Runway [ref:q_001]"
      />
    )

    expect(screen.queryByRole('region', { name: 'Thinking timeline' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Thought for 1\.0s/ }))

    expect(screen.getByRole('region', { name: 'Thinking timeline' })).toBeInTheDocument()
    expect(screen.getByText(/\[ref:q_001\]/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Thought for 1\.0s/ }))

    expect(screen.queryByRole('region', { name: 'Thinking timeline' })).not.toBeInTheDocument()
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

    await user.click(screen.getByRole('button', { name: /Thought for 2\.5s/ }))
  })

  it('keeps inline ref markers visible in reasoning text', () => {
    render(
      <ThinkingBlock
        steps={[]}
        startTime={0}
        isComplete={false}
        reasoningText="**Facts** Runway [ref:q_001]"
      />
    )

    expect(screen.getByText(/\[ref:q_001\]/)).toBeInTheDocument()
  })

  it('uses accumulated reasoning text when retained timeline deltas are shorter', () => {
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
                user_facing_name: 'fact citation & ref markers',
                group: 'runtime',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                state: 'success',
                label: null,
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
        reasoningText="first chunk middle chunk last chunk"
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Thinking timeline' }))
    expect(screen.getByText(/first chunk middle chunk last chunk/)).toBeInTheDocument()
    expect(screen.queryByText(/^last chunk$/)).not.toBeInTheDocument()
    expect(timeline.getByText('fact citation & ref markers')).toBeInTheDocument()
  })

  it('prefers structured display labels for the live stage header', () => {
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
                user_facing_name: 'Tool Search',
                group: 'runtime',
                collapse_kind: 'search',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                state: 'running',
                label: 'Searching the tool catalog',
              },
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getByRole('region', { name: 'Thinking timeline' })).toBeInTheDocument()
    expect(screen.getAllByText('Searching the tool catalog').length).toBeGreaterThan(0)
    expect(screen.queryByText('Calling tool_search')).not.toBeInTheDocument()
  })

  it('does not remount shimmer when the live stage label changes', () => {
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
                user_facing_name: 'Transaction Match',
                group: 'proposal',
                collapse_kind: 'default',
                result_kind: 'text',
                transparent_wrapper: false,
                render_grouped: false,
                state: 'success',
                label: 'Found a strong recent match on 汇丰One(3197)',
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
              skills: ['inv-stock-eval', 'fs-dcf-model'],
            },
          },
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    expect(screen.getAllByText('Matched 2 skills').length).toBeGreaterThan(0)
    await user.click(screen.getAllByRole('button')[1])

    expect(screen.getByText('Skills')).toBeInTheDocument()
    expect(screen.getByText('inv-stock-eval')).toBeInTheDocument()
    expect(screen.getByText('fs-dcf-model')).toBeInTheDocument()
  })

  it('renders every Skill load as its own Learned row (distinct call_ids)', () => {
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
          user_facing_name: friendlyName,
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          state: 'success',
          label: null,
        },
      },
    })

    render(
      <ThinkingBlock
        steps={[
          skillResultStep('call_1', 'fact citation & ref markers', 1),
          skillResultStep('call_2', 'pf finance manager', 2),
        ]}
        startTime={0}
        isComplete={false}
      />
    )

    const timeline = within(screen.getByRole('region', { name: 'Thinking timeline' }))
    expect(timeline.getAllByText('fact citation & ref markers').length).toBeGreaterThan(0)
    expect(timeline.getAllByText('pf finance manager').length).toBeGreaterThan(0)
  })

  it('keeps run cost in the collapsed thinking title without showing it inline', () => {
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
    expect(header).toHaveTextContent('Thought for 0.1s')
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
          user_facing_name: 'fact citation & ref markers',
          group: 'runtime',
          collapse_kind: 'default',
          result_kind: 'text',
          transparent_wrapper: false,
          render_grouped: false,
          state: 'success',
          label: null,
        },
      },
    })

    render(<ThinkingBlock steps={[step(1), step(2)]} startTime={0} isComplete={false} />)

    const timeline = within(screen.getByRole('region', { name: 'Thinking timeline' }))
    expect(timeline.getAllByText('fact citation & ref markers')).toHaveLength(1)
  })
})
