/**
 * MemoryDeleteDialog tests
 *
 * Contracts under test:
 *   - Submit is gated on the operator typing the memory's exact title.
 *   - On confirm, DELETE /admin/memory/curated/{id}?user_id=... fires.
 *   - For `user_profile` memories an extra red banner is rendered (this
 *     is the only sensitivity gate the UI surfaces today; the backend
 *     allows the delete).
 */

import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryDeleteDialog } from '../MemoryDeleteDialog'
import { getHeader, jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

const PROFILE_MEMORY = {
  id: '22222222-2222-2222-2222-222222222222',
  user_id: 'alice',
  memory_type: 'user_profile',
  title: 'Risk tolerance',
  body: 'Conservative investor',
  source: 'agent',
  source_session_id: null,
  confidence: 0.8,
  superseded_by: null,
  last_referenced_at: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const PLAYBOOK_MEMORY = { ...PROFILE_MEMORY, memory_type: 'playbook' }

describe('MemoryDeleteDialog', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('disables delete until the title is typed exactly', async () => {
    renderWithClient(
      <MemoryDeleteDialog open onOpenChange={vi.fn()} memory={PROFILE_MEMORY} userId="alice" />
    )
    const submit = await screen.findByTestId('memory-delete-submit')
    expect(submit).toBeDisabled()

    const input = await screen.findByTestId('memory-delete-confirm-input')
    fireEvent.change(input, { target: { value: 'wrong' } })
    expect(submit).toBeDisabled()

    fireEvent.change(input, { target: { value: PROFILE_MEMORY.title } })
    expect(submit).not.toBeDisabled()
  })

  it('shows the sensitive banner for user_profile rows', async () => {
    renderWithClient(
      <MemoryDeleteDialog open onOpenChange={vi.fn()} memory={PROFILE_MEMORY} userId="alice" />
    )
    expect(await screen.findByTestId('memory-delete-sensitive')).toBeInTheDocument()
  })

  it('does not show the sensitive banner for non-protected types', () => {
    renderWithClient(
      <MemoryDeleteDialog open onOpenChange={vi.fn()} memory={PLAYBOOK_MEMORY} userId="alice" />
    )
    expect(screen.queryByTestId('memory-delete-sensitive')).not.toBeInTheDocument()
  })

  it('calls DELETE with user_id and closes on success', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (_, init) => init?.method === 'DELETE',
        handler: (url, init) => {
          calls.push({ url, init })
          return jsonResponse(200, { deleted: true, memory_id: PROFILE_MEMORY.id })
        },
      },
    ])

    const onOpenChange = vi.fn()
    renderWithClient(
      <MemoryDeleteDialog open onOpenChange={onOpenChange} memory={PROFILE_MEMORY} userId="alice" />
    )

    const input = await screen.findByTestId('memory-delete-confirm-input')
    fireEvent.change(input, { target: { value: PROFILE_MEMORY.title } })
    fireEvent.click(await screen.findByTestId('memory-delete-submit'))

    await waitFor(() => expect(calls.length).toBe(1))
    expect(calls[0].url).toContain(`/admin/memory/curated/${PROFILE_MEMORY.id}`)
    expect(calls[0].url).toContain('user_id=alice')
    expect(getHeader(calls[0].init, 'X-Vestry-Admin')).toBe('1')
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })
})
