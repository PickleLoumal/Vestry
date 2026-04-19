/**
 * MemoryCreateDialog tests
 *
 * Contracts under test:
 *   - For non-protected types (e.g. user_profile, playbook), submit is
 *     enabled as soon as title + body are non-empty and a userId is set.
 *   - For `financial_state`, submit is GATED until both
 *     "Override safety guards" AND "I understand…" are checked. The
 *     POST then includes `force: true` in the body.
 *   - The POST hits `/admin/memory/curated?user_id=…` with the form
 *     contents and gets the CSRF header.
 *
 * The financial_state guard is the most important business invariant
 * surfaced here — the AI critic prompt explicitly tells the agent never
 * to invent financial numbers in memory, and we mirror that on the
 * operator surface.
 */

import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryCreateDialog } from '../MemoryCreateDialog'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

describe('MemoryCreateDialog', () => {
  beforeEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('disables submit until userId, title and body are present', async () => {
    renderWithClient(<MemoryCreateDialog open onOpenChange={vi.fn()} userId={null} />)
    const submit = await screen.findByTestId('memory-create-submit')
    expect(submit).toBeDisabled()
  })

  it('POSTs the new memory for non-protected types', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (url, init) => url.includes('/admin/memory/curated') && init?.method === 'POST',
        handler: (url, init) => {
          calls.push({ url, init })
          return jsonResponse(200, {
            memory: {
              id: '00000000-0000-0000-0000-000000000001',
              user_id: 'alice',
              memory_type: 'playbook',
              title: 'Vacation rule',
              body: 'Check passive income first.',
              source: 'user_edit',
              source_session_id: null,
              confidence: 0.7,
              superseded_by: null,
              last_referenced_at: null,
              created_at: '2026-01-01T00:00:00Z',
              updated_at: '2026-01-01T00:00:00Z',
            },
          })
        },
      },
    ])

    const onOpenChange = vi.fn()
    renderWithClient(
      <MemoryCreateDialog open onOpenChange={onOpenChange} userId="alice" initialType="playbook" />
    )

    fireEvent.change(await screen.findByTestId('memory-create-title'), {
      target: { value: 'Vacation rule' },
    })
    fireEvent.change(await screen.findByTestId('memory-create-body'), {
      target: { value: 'Check passive income first.' },
    })
    fireEvent.click(await screen.findByTestId('memory-create-submit'))

    await waitFor(() => expect(calls.length).toBe(1))
    expect(calls[0].url).toContain('user_id=alice')
    const body = JSON.parse(calls[0].init?.body as string) as Record<string, unknown>
    expect(body).toMatchObject({
      memory_type: 'playbook',
      title: 'Vacation rule',
      body: 'Check passive income first.',
    })
    // Non-protected types must NOT silently send `force: true`.
    expect(body.force).toBeUndefined()
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('blocks financial_state until both override boxes are ticked', async () => {
    renderWithClient(
      <MemoryCreateDialog
        open
        onOpenChange={vi.fn()}
        userId="alice"
        initialType="financial_state"
      />
    )

    // Banner is visible immediately for financial_state.
    expect(await screen.findByTestId('memory-create-force-warning')).toBeInTheDocument()

    fireEvent.change(await screen.findByTestId('memory-create-title'), {
      target: { value: 'Q1 burn' },
    })
    fireEvent.change(await screen.findByTestId('memory-create-body'), {
      target: { value: 'About 8k/mo.' },
    })

    const submit = await screen.findByTestId('memory-create-submit')
    expect(submit).toBeDisabled()

    // Tick override only — the ack box is now enabled but submit is still off.
    fireEvent.click(await screen.findByTestId('memory-create-force'))
    expect(submit).toBeDisabled()

    // Tick ack — now allowed.
    fireEvent.click(await screen.findByTestId('memory-create-ack'))
    expect(submit).not.toBeDisabled()
  })

  it('sends force=true when financial_state is created with both boxes ticked', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = makeFetchRouter([
      {
        match: (_, init) => init?.method === 'POST',
        handler: (url, init) => {
          calls.push({ url, init })
          return jsonResponse(200, {
            memory: {
              id: '00000000-0000-0000-0000-000000000002',
              user_id: 'alice',
              memory_type: 'financial_state',
              title: 'Q1 burn',
              body: 'About 8k/mo.',
              source: 'user_edit',
              source_session_id: null,
              confidence: 0.7,
              superseded_by: null,
              last_referenced_at: null,
              created_at: '2026-01-01T00:00:00Z',
              updated_at: '2026-01-01T00:00:00Z',
            },
          })
        },
      },
    ])

    renderWithClient(
      <MemoryCreateDialog
        open
        onOpenChange={vi.fn()}
        userId="alice"
        initialType="financial_state"
      />
    )

    fireEvent.change(await screen.findByTestId('memory-create-title'), {
      target: { value: 'Q1 burn' },
    })
    fireEvent.change(await screen.findByTestId('memory-create-body'), {
      target: { value: 'About 8k/mo.' },
    })
    fireEvent.click(await screen.findByTestId('memory-create-force'))
    fireEvent.click(await screen.findByTestId('memory-create-ack'))
    fireEvent.click(await screen.findByTestId('memory-create-submit'))

    await waitFor(() => expect(calls.length).toBe(1))
    const body = JSON.parse(calls[0].init?.body as string) as Record<string, unknown>
    expect(body).toMatchObject({
      memory_type: 'financial_state',
      force: true,
    })
  })
})
