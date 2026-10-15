import { expect, it } from 'vitest'
import type { EvidenceItem } from '@vestry/runtime-contracts'
import { webPublicationDate } from './webPublicationDate'
const evidence = (body: string, metadata = {}) => ({ tool_name: 'web_fetch', display_value: body, metadata }) as EvidenceItem

it('prefers explicit publication metadata over page text and capture time', () => {
  expect(webPublicationDate(evidence('Published: 2025-01-01', { published_at: '2026-10-13T08:31:00+11:00' }))).toBe('2026-10-13T08:31:00+11:00')
  expect(webPublicationDate(evidence('', { fetched_at: '2026-10-15' }))).toBeNull()
})
it('recovers the historical article header without treating body dates as publication', () => {
  expect(webPublicationDate(evidence('Title\nAuthor\nLead Writer\n\nTue 13 Oct 2026, 08:31 AEDT (1h ago)\n\n∙6 min read\nBody'))).toBe('2026-10-13')
  expect(webPublicationDate(evidence('The event took place 2026-10-13.'))).toBeNull()
  expect(webPublicationDate(evidence('Updated: 2026-10-14\n3 min read'))).toBeNull()
  expect(webPublicationDate(evidence('31 Feb 2026\n3 min read'))).toBeNull()
  expect(webPublicationDate(evidence('Published: 2026-10-13\nPublished: 2026-10-14'))).toBeNull()
})
it('handles nested metadata and explicitly labeled legacy dates', () => {
  expect(webPublicationDate(evidence('', { detail: { page_age: '2026-10-13' } }))).toBe('2026-10-13')
  expect(webPublicationDate(evidence('Published on 2026-10-13'))).toBe('2026-10-13')
})
