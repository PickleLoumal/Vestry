import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SkillsPage } from './SkillsPage'

const apiMocks = vi.hoisted(() => ({
  customFetch: vi.fn(),
}))

vi.mock('@/shared/api', () => ({
  customFetch: apiMocks.customFetch,
}))

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <SkillsPage />
    </QueryClientProvider>
  )
}

describe('SkillsPage', () => {
  beforeEach(() => {
    apiMocks.customFetch.mockReset().mockResolvedValue({
      items: [
        {
          id: 'dream-profile',
          display_name: 'Dream profile consolidation',
          description: "Safely maintain the current user's Dream Profile.",
          when_to_use: 'Use from the Dream automation.',
          body_markdown: '# Dream profile consolidation',
          source_files: [],
          allowed_tools: ['dream_profile_snapshot_read', 'dream_profile_commit'],
        },
        {
          id: 'budget-review',
          display_name: 'Budget review',
          domain: 'personal_finance',
          description: 'Review household cash flow.',
          when_to_use: 'Use for budget questions.',
          body_markdown: '# Budget review',
          source_files: [],
          allowed_tools: ['ledger_read'],
        },
      ],
    })
  })

  it('hides the Dream automation skill from the frontend catalog', async () => {
    renderPage()

    expect(await screen.findByText('Budget review')).toBeInTheDocument()
    expect(screen.queryByText('Dream profile consolidation')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /All domains\s*1/ })).toBeInTheDocument()
  })
})
