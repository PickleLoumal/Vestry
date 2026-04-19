/**
 * MemoryEditDialog tests
 *
 * Contract under test:
 *   - On submit, PATCH /admin/memory/curated/{id} is called with the
 *     `new_title`, `new_body`, and `confidence` fields from the form
 *     (so the backend's `supersede` path is hit, not an in-place update).
 *   - The CSRF header X-Vestry-Admin: 1 is stamped automatically by the
 *     adminClient (since this test routes through the real adminClient).
 *   - The dialog closes on success.
 */

import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryEditDialog } from '../MemoryEditDialog'
import { getHeader, jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

const SAMPLE_MEMORY = {
  id: '11111111-1111-1111-1111-111111111111',
  user_id: 'alice',
  memory_type: 'user_profile',
  title: 'Risk tolerance',
  body: 'Conservative investor',
  source: 'user_edit',
  source_session_id: null,
  confidence: 0.7,
  superseded_by: null,
  last_referenced_at: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

describe('MemoryEditDialog', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('PATCHes the supersede endpoint with the edited fields', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (url, init) => url.includes('/admin/memory/curated/') && init?.method === 'PATCH',
        handler: (url, init) => {
          calls.push({ url, init })
          return jsonResponse(200, {
            old_id: SAMPLE_MEMORY.id,
            new: { ...SAMPLE_MEMORY, title: 'Updated', body: 'New body', confidence: 0.9 },
          })
        },
      },
    ])

    const onOpenChange = vi.fn()
    renderWithClient(
      <MemoryEditDialog open onOpenChange={onOpenChange} memory={SAMPLE_MEMORY} userId="alice" />
    )

    const titleInput = (await screen.findByTestId('memory-edit-title')) as HTMLInputElement
    const bodyInput = (await screen.findByTestId('memory-edit-body')) as HTMLTextAreaElement
    expect(titleInput.value).toBe(SAMPLE_MEMORY.title)
    expect(bodyInput.value).toBe(SAMPLE_MEMORY.body)

    fireEvent.change(titleInput, { target: { value: 'Updated' } })
    fireEvent.change(bodyInput, { target: { value: 'New body' } })

    const submit = await screen.findByTestId('memory-edit-submit')
    fireEvent.click(submit)

    await waitFor(() => expect(calls.length).toBe(1))
    const body = JSON.parse(calls[0].init?.body as string) as Record<string, unknown>
    expect(body).toMatchObject({
      new_title: 'Updated',
      new_body: 'New body',
      confidence: 0.7,
    })
    expect(calls[0].url).toContain(SAMPLE_MEMORY.id)
    expect(calls[0].url).toContain('user_id=alice')

    expect(getHeader(calls[0].init, 'X-Vestry-Admin')).toBe('1')

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('disables submit when title or body is blank', async () => {
    renderWithClient(
      <MemoryEditDialog open onOpenChange={vi.fn()} memory={SAMPLE_MEMORY} userId="alice" />
    )
    const titleInput = (await screen.findByTestId('memory-edit-title')) as HTMLInputElement
    fireEvent.change(titleInput, { target: { value: '   ' } })
    const submit = await screen.findByTestId('memory-edit-submit')
    expect(submit).toBeDisabled()
  })
})
