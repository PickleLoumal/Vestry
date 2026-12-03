import { describe, expect, it } from 'vitest'

import { parseAttributedAnswer } from '@vestry/runtime-contracts'

import { APPLE_AFFORDABILITY_ANSWER } from './affordability'
import { createAttributedDemoAnswer } from './attributedDemoAnswer'
import { DEMO_CHECKUP_ANSWER } from './citation'
import { DEMO_CASH_ANSWER, DEMO_TOKYO_ANSWER } from './heroAnswers'

describe('createAttributedDemoAnswer', () => {
  it('builds a closed claim-to-evidence graph for an attributed sentence', () => {
    const answer = createAttributedDemoAnswer({
      id: 'cash-position',
      blocks: [
        {
          type: 'paragraph',
          claimType: 'numeric',
          inlines: [
            'Liquid assets stand at ',
            {
              evidence: {
                evidenceId: 'liquid-assets',
                label: 'Liquid assets',
                displayValue: 'HK$5,880,000',
                decimalValue: '5880000',
                dimension: 'currency',
                canonicalUnit: 'HKD',
                currency: 'HKD',
                source: 'ledger',
                toolName: 'get_net_worth',
                locator: 'net_worth.liquid_assets',
              },
            },
            '.',
          ],
        },
      ],
    })

    expect(() => parseAttributedAnswer(answer)).not.toThrow()
    expect(answer.document.plain_text).toBe('Liquid assets stand at HK$5,880,000.')
    expect(answer.attribution.claims).toEqual([
      expect.objectContaining({
        claim_text: 'Liquid assets stand at HK$5,880,000.',
        claim_type: 'numeric',
      }),
    ])
    expect(answer.attribution.edges[0]?.bindings).toEqual([
      expect.objectContaining({ evidence_id: 'liquid-assets', necessity: 'necessary' }),
    ])
  })

  it('represents multi-source support as one joint edge', () => {
    const answer = createAttributedDemoAnswer({
      id: 'reserve-comparison',
      blocks: [
        {
          type: 'paragraph',
          claimType: 'comparative',
          inlines: [
            'Runway is ',
            {
              evidence: {
                evidenceId: 'runway',
                label: 'Zero-income runway',
                displayValue: '36.3 months',
                decimalValue: '36.3',
                dimension: 'duration',
                canonicalUnit: 'month',
                source: 'calc',
                toolName: 'survival_runway',
                locator: 'runway.zero_income_months',
              },
            },
            ', above the conventional ',
            {
              evidence: {
                evidenceId: 'reserve-standard',
                label: 'Emergency reserve standard',
                displayValue: '3–6 months',
                source: 'web',
                toolName: 'web_search',
                locator: 'guidance.emergency_reserve',
              },
            },
            ' range.',
          ],
        },
      ],
    })

    expect(() => parseAttributedAnswer(answer)).not.toThrow()
    expect(answer.attribution.edges[0]).toEqual(
      expect.objectContaining({ support_mode: 'joint', relation: 'supports' })
    )
    expect(answer.attribution.edges[0]?.bindings).toHaveLength(2)
  })

  it('keeps every landing answer closed under the production attribution contract', () => {
    const answers = [
      DEMO_CHECKUP_ANSWER,
      DEMO_TOKYO_ANSWER,
      DEMO_CASH_ANSWER,
      APPLE_AFFORDABILITY_ANSWER,
    ]

    for (const answer of answers) {
      expect(() => parseAttributedAnswer(answer)).not.toThrow()
      expect(answer.attribution.claims.length).toBeGreaterThan(0)
      expect(answer.attribution.claims).toHaveLength(answer.attribution.assessments.length)
    }
  })
})
