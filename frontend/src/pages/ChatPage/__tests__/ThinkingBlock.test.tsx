import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('framer-motion', () => {
  const motion = new Proxy(
    {},
    {
      get:
        () =>
        ({ children, ...props }: { children?: ReactNode }) => <div {...props}>{children}</div>,
    }
  )

  return {
    motion,
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
    useReducedMotion: () => true,
  }
})

import { ThinkingBlock } from '../ThinkingBlock'

describe('ThinkingBlock', () => {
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

    expect(screen.getAllByText('Searching the tool catalog').length).toBeGreaterThan(0)
    expect(screen.queryByText('Calling tool_search')).not.toBeInTheDocument()
  })
})
