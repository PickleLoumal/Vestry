import type { Automation } from '@/features/automations/types'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { OverviewAutomationPreviewView, OverviewExpertTeamView } from './OverviewAutomationPreview'

describe('OverviewAutomationPreviewView budget progress', () => {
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
})

describe('OverviewExpertTeamView', () => {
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
              run: null,
              preview: {
                schema_version: 1,
                title: 'Dining spend rose while subscriptions stayed flat',
                summary: 'The full result summary.',
                full_text: 'The full verified result.',
                document_id: 'document-1',
                document_digest: 'a'.repeat(64),
                source: 'answer_document_extract',
                verified: true,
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
    expect(screen.queryByText('Review spending every week.')).not.toBeInTheDocument()
  })
})
