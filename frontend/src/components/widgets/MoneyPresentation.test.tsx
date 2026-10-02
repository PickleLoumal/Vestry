import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { attributedAnswerDisplayText, parseAttributedAnswer } from '@vestry/runtime-contracts'
import { AttributedAnswerRenderer } from './AttributedAnswerRenderer'
import fixture from './__fixtures__/money-presentation.json'

describe('server money presentation across historical answer surfaces', () => {
  it('keeps old proof text while the body, inspector and copy use the same server value', () => {
    const answer = parseAttributedAnswer(fixture.monthly)
    expect(answer.document.plain_text).toContain('HKD 31,701.46/月')
    expect(attributedAnswerDisplayText(answer)).toBe('Expenses: 31,701.46 HKD/月.')
    const { container } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'money-history',
          revealOrigin: 'immediate',
          ...answer,
        }}
      />
    )
    expect(container.querySelector('[data-evidence-id]')).toHaveTextContent('31,701.46 HKD/月')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Monthly expenses' }))
    expect(screen.getByRole('button', { name: /Monthly expenses.*31,701.46/ })).toBeInTheDocument()
    expect(screen.getByRole('dialog')).not.toHaveTextContent('HKD 31,701.46')
    expect(screen.getByRole('dialog')).toHaveTextContent('Expenses: 31,701.46 HKD/月.')
    expect(fixture.monthly.attribution.evidence[0].display_value).toBe('HKD 31,701.46/月')
  })

  it('does not turn an exact server amount into a JavaScript floating point number', () => {
    const answer = parseAttributedAnswer(fixture.large)
    const { container } = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'canonical',
          itemId: 'large-money',
          revealOrigin: 'immediate',
          ...answer,
        }}
      />
    )
    expect(container.querySelector('[data-evidence-id]')).toHaveTextContent(
      '9,007,199,254,740,993.12 HKD'
    )
    expect(attributedAnswerDisplayText(answer)).toContain('9,007,199,254,740,993.12 HKD')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect evidence for Monthly expenses' }))
    expect(screen.getByText('9,007,199,254,740,993')).toBeInTheDocument()
  })
})
