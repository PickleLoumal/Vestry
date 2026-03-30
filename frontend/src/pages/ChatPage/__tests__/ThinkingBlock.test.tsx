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
})
