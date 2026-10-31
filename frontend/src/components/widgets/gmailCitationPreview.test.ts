import type { EvidenceItem } from '@vestry/runtime-contracts'
import { describe, expect, it } from 'vitest'
import { gmailCitationPreview } from './gmailCitationPreview'

const item = (locator: string, display_value: string) => ({
  locator, display_value, metadata: { plugin: 'gmail' },
}) as EvidenceItem

describe('Gmail preview content', () => {
  it('uses a search snippet, excluding subject and sender headers', () => {
    expect(gmailCitationPreview([
      item('messages.0.payload.headers.0.value', 'Subject'),
      item('messages.0.payload.headers.1.value', 'sender@example.com'),
      item('messages.0.snippet', 'Actual message content'),
    ])).toBe('Actual message content')
  })
  it('keeps complete plain text for CSS line clamping rather than truncating evidence', () => {
    const body = 'Full mail body. '.repeat(100)
    expect(gmailCitationPreview([item('messages.0.payload.body.content', body)])).toBe(body.trim())
  })
  it('supports historical flattened body evidence', () => {
    expect(gmailCitationPreview([item('messages.0.parts.0.text', 'Historical body')])).toBe('Historical body')
  })
  it('does not invent body content when a citation contains only headers', () => {
    expect(gmailCitationPreview([item('messages.0.payload.headers.0.value', 'Subject')])).toBeNull()
  })
})
