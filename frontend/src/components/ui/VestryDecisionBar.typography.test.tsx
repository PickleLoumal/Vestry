import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { render, screen } from '@testing-library/react'
import { parse } from 'postcss'
import { describe, expect, it } from 'vitest'
import { VestryDecisionPill, VestryDecisionRequest } from './VestryDecisionBar'

const styles = parse(readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8'))
let compactResetSelector = ''
styles.walkRules((rule) => {
  if (
    rule.selector.includes('.vestry-compact-typography') &&
    rule.selector.includes('span:not(.sr-only)')
  ) {
    compactResetSelector = rule.selector
  }
})

describe('decision typography ownership', () => {
  it('excludes decision text and buttons from the workspace reset, while retaining ordinary prose and Approved pill behavior', () => {
    render(
      <div className="vestry-compact-typography">
        <p>Ordinary chat text</p>
        <VestryDecisionRequest
          icon={RepeatIcon}
          iconLabel="Subscription"
          message="Update Google One"
          secondaryText="19.99 USD/month · Visa Gold"
          pendingAction={null}
          onDecision={() => undefined}
          approveLabel="Approve"
          rejectLabel="Reject"
        />
        <VestryDecisionPill outcome="authorized" authorizedLabel="Approved" />
      </div>
    )
    expect(compactResetSelector).not.toBe('')
    const message = screen.getByText('Update Google One')
    const details = screen.getByText('19.99 USD/month · Visa Gold')
    expect(message.matches(compactResetSelector)).toBe(false)
    expect(details.matches(compactResetSelector)).toBe(false)
    expect(message).toHaveClass('text-[13px]')
    expect(details).toHaveClass('text-[12px]')
    for (const button of screen.getAllByRole('button')) {
      expect(button.matches(compactResetSelector)).toBe(false)
      for (const child of button.querySelectorAll('span')) {
        expect(child.matches(compactResetSelector)).toBe(false)
      }
    }
    expect(screen.getByText('Ordinary chat text').matches(compactResetSelector)).toBe(true)
    expect(screen.getByText('Approved').matches(compactResetSelector)).toBe(true)
  })
})
