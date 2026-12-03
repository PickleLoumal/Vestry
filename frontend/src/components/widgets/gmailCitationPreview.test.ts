import type { EvidenceItem } from '@vestry/runtime-contracts'
import { describe, expect, it } from 'vitest'
import { gmailPreview } from '@/lib/gmailPreview'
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
  it('uses the selected Gmail body and attachment metadata in previews and citations', () => {
    const value = 'Receipt says <br> literally'
    const preview = gmailPreview({
      id: 'm', format: 'readable', headers: [{ name: 'From', value: 'bank@example.test' }],
      body: [{ part_id: '0.1', mime_type: 'text/html', text: value }],
      attachments: [{ part_id: '1', filename: 'invoice.pdf', mime_type: 'application/pdf', size: 100 }],
    })
    expect(preview?.from).toBe('bank@example.test')
    expect(preview?.body).toEqual([{ text: value, html: false }])
    expect(preview?.attachments[0]?.name).toBe('invoice.pdf')
    expect(gmailCitationPreview([{
      ...item('messages.0.body.0.text', value), metadata: { plugin: 'gmail', format: 'readable', part_id: '0.1' },
    }])).toBe(value)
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
