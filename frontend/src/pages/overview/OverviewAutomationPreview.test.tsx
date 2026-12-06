import type { Automation, AutomationRun } from '@/features/automations/types'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import {
  OverviewAutomationPreviewView,
  OverviewExpertTeamView,
  overviewExperts,
  sortExpertsByUpdatedAt,
} from './OverviewAutomationPreview'

function expertFixture(
  id: string,
  name: string,
  updatedAt: string | null
): {
  automation: Automation
  run: AutomationRun | null
  preview: null
} {
  return {
    automation: {
      id,
      name,
      instruction: `${name} instruction`,
    } as Automation,
    run: updatedAt
      ? ({
          id: `run-${id}`,
          automation_id: id,
          status: 'succeeded',
          updated_at: updatedAt,
          created_at: updatedAt,
          attempts: [],
        } as AutomationRun)
      : null,
    preview: null,
  }
}

describe('OverviewAutomationPreviewView budget progress', () => {
  it('opens profile settings from the profile avatar', () => {
    const onOpenProfile = vi.fn()
    render(
      <OverviewAutomationPreviewView
        automations={[]}
        automation={null}
        run={null}
        preview={null}
        avatarLabel="Jiajun"
        onOpenProfile={onOpenProfile}
        showExpertTeam={false}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Open profile settings' }))

    expect(onOpenProfile).toHaveBeenCalledOnce()
  })

  it('shows the spent and total budget amounts beneath the percentage', () => {
    render(
      <OverviewAutomationPreviewView
        automations={[]}
        automation={null}
        run={null}
        preview={null}
        budgetProgress={95.9}
        budgetSpentAmount={23_963.62}
        budgetTotalAmount={25_000}
        budgetCurrency="HKD"
        showExpertTeam={false}
      />
    )

    expect(screen.getByText('23,963.62 HKD / 25,000.00 HKD')).toBeInTheDocument()
    expect(screen.queryByText('Monthly budget used')).not.toBeInTheDocument()
  })

  it('exposes pace and projected ring markers with amount tooltips', () => {
    render(
      <OverviewAutomationPreviewView
        automations={[]}
        automation={null}
        run={null}
        preview={null}
        budgetProgress={2.8}
        budgetSpentAmount={710.14}
        budgetTotalAmount={25_000}
        budgetCurrency="HKD"
        budgetPaceMarker={3}
        budgetPaceAmount={750}
        budgetProjectedAmount={24_353.61}
        showExpertTeam={false}
      />
    )

    expect(
      screen.getByRole('figure', {
        name: /pace marker at 3 percent.*projected marker at 97 percent/i,
      })
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Expected pace 750\.00 HKD/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Projected 24,353\.61 HKD/i })).toBeInTheDocument()
  })

  it('merges adjacent marker hotspots into one accessible tooltip control', () => {
    render(
      <OverviewAutomationPreviewView
        automations={[]}
        automation={null}
        run={null}
        preview={null}
        budgetProgress={50}
        budgetSpentAmount={12_500}
        budgetTotalAmount={25_000}
        budgetCurrency="HKD"
        budgetPaceMarker={50}
        budgetPaceAmount={12_500}
        budgetProjectedAmount={13_250}
        showExpertTeam={false}
      />
    )

    expect(
      screen.getByRole('button', {
        name: /Expected pace 12,500\.00 HKD; Projected 13,250\.00 HKD/i,
      })
    ).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /monthly budget/i })).not.toBeInTheDocument()
  })
})

describe('sortExpertsByUpdatedAt', () => {
  it('orders experts by latest run update time, newest first', () => {
    const sorted = sortExpertsByUpdatedAt([
      expertFixture('a', 'One hour ago', '2026-07-31T12:00:00Z'),
      expertFixture('b', 'Nine hours ago', '2026-07-31T04:00:00Z'),
      expertFixture('c', 'Twelve minutes ago', '2026-07-31T12:48:00Z'),
      expertFixture('d', 'Never run', null),
    ])

    expect(sorted.map((item) => item.automation.id)).toEqual(['c', 'a', 'b', 'd'])
  })
})

describe('OverviewExpertTeamView', () => {
  const published = {
    schema_version: 2, title: 'Published review', summary: 'Summary', full_text: 'Report',
    document_id: 'doc', document_digest: 'a'.repeat(64), publication_availability: 'available',
    publication_verification_status: 'passed', source: 'verified_answer_output',
  } as const

  it.each(['failed', 'cancelled'] as const)('keeps the expert accessible after a %s run', (status) => {
    const expert = expertFixture('a', 'Weekly review', '2026-07-31T12:00:00Z')
    const run = { ...expert.run!, status, result: published }
    const onOpen = vi.fn()
    render(
      <MemoryRouter>
        <OverviewExpertTeamView experts={overviewExperts([expert.automation], [run])} onOpenExpert={onOpen} />
      </MemoryRouter>
    )
    expect(screen.queryByText('Published review')).not.toBeInTheDocument()
    expect(screen.getByText('View expert')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open Weekly review' }))
    expect(onOpen.mock.calls[0][0].run).toBeNull()
  })

  it('keeps the report and a newer approval linked to their own sessions', () => {
    const expert = expertFixture('a', 'Weekly review', '2026-07-31T12:00:00Z')
    const report = { ...expert.run!, result: published, attempts: [{ session_id: 'report-session' }] } as AutomationRun
    const approval = { ...report, id: 'next', status: 'needs_approval', result: null, attempts: [{ session_id: 'approval-session' }] } as AutomationRun
    const onOpen = vi.fn()
    render(
      <MemoryRouter>
        <OverviewExpertTeamView experts={overviewExperts([expert.automation], [report, approval])} onOpenExpert={onOpen} />
      </MemoryRouter>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open Published review' }))
    expect(onOpen.mock.calls[0][0].run).toBe(report)
    expect(screen.getByRole('link', { name: 'Review approval request' })).toHaveAttribute('href', '/chat?session=approval-session')
  })

  it('covers the complete expert image frame at every card aspect ratio', () => {
    render(
      <MemoryRouter>
        <OverviewExpertTeamView
          experts={[expertFixture('a', 'Responsive expert', '2026-07-31T12:00:00Z')]}
        />
      </MemoryRouter>
    )

    const card = screen.getByRole('button', { name: 'Open Responsive expert' })
    const coverImage = card.querySelector('.bg-cover')

    expect(coverImage).not.toBeNull()
    expect(coverImage).toHaveClass('bg-cover', 'bg-center', 'scale-[1.06]')
    expect(coverImage?.parentElement).toHaveClass('h-36', 'rounded-[18px]', 'overflow-hidden')
  })

  it('renders cards newest-updated first', () => {
    render(
      <MemoryRouter>
        <OverviewExpertTeamView
          experts={[
            expertFixture('a', 'Older expert', '2026-07-31T04:00:00Z'),
            expertFixture('b', 'Newest expert', '2026-07-31T12:48:00Z'),
            expertFixture('c', 'Mid expert', '2026-07-31T12:00:00Z'),
          ]}
        />
      </MemoryRouter>
    )

    const cards = screen.getAllByRole('button', { name: /Open / })
    expect(cards[0]).toHaveAccessibleName(/Newest expert/)
    expect(cards[1]).toHaveAccessibleName(/Mid expert/)
    expect(cards[2]).toHaveAccessibleName(/Older expert/)
  })

  it('uses the generated automation output title as the card headline', () => {
    const automation = {
      id: 'automation-1',
      name: 'Weekly spending review',
      instruction: 'Review spending every week.',
      meta: {
        avatar: {
          variant: 'marble',
          seed: 'weekly-spending-review',
          colors: ['#111827', '#075985', '#38BDF8', '#E0F2FE'],
        },
      },
    } as Automation

    render(
      <MemoryRouter>
        <OverviewExpertTeamView
          experts={[
            {
              automation,
              run: {
                id: 'run-1',
                automation_id: automation.id,
                status: 'succeeded',
                attempts: [{ memory_status: 'failed' }],
              } as AutomationRun,
              preview: {
                schema_version: 2,
                title: 'Dining spend rose while subscriptions stayed flat',
                summary: 'The full result summary.',
                full_text: 'The full verified result.',
                document_id: 'document-1',
                document_digest: 'a'.repeat(64),
                publication_availability: 'available',
                publication_verification_status: 'passed',
                source: 'verified_answer_output',
              },
            },
          ]}
        />
      </MemoryRouter>
    )

    expect(
      screen.getByRole('heading', {
        name: 'Dining spend rose while subscriptions stayed flat',
      })
    ).toBeInTheDocument()
    expect(screen.getByText('The full result summary.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Open Dining spend rose/ })).toBeInTheDocument()
    expect(screen.getByText('Report ready · memory was not updated')).toBeInTheDocument()
    expect(screen.queryByText('Review spending every week.')).not.toBeInTheDocument()
  })

  it('renders available publication metadata when verification is claim-flagged', () => {
    const automation = {
      id: 'automation-1',
      name: 'Weekly spending review',
      instruction: 'Review spending every week.',
    } as Automation

    render(
      <MemoryRouter>
        <OverviewExpertTeamView
          experts={[
            {
              automation,
              run: {
                id: 'run-1',
                automation_id: automation.id,
                status: 'succeeded',
                attempts: [],
              } as AutomationRun,
              preview: {
                schema_version: 2,
                title: 'Cash flow needs review',
                summary: 'Some claim details in this report require review.',
                full_text: 'The complete verified report remains available.',
                document_id: 'document-1',
                document_digest: 'a'.repeat(64),
                publication_availability: 'available',
                publication_verification_status: 'flagged',
                source: 'verified_answer_output',
              },
            },
          ]}
        />
      </MemoryRouter>
    )

    expect(screen.getByRole('heading', { name: 'Cash flow needs review' })).toBeInTheDocument()
    expect(screen.getByText('Some claim details in this report require review.')).toBeInTheDocument()
    expect(screen.queryByText(/Quick preview unavailable/)).not.toBeInTheDocument()
  })
})
