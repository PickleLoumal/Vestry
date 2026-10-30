import { act, render as renderView, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('@/lib/userClient', () => ({ userClient: api }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: null }) }))

import { AiProviderKeysPage } from './AiProviderKeysPage'

function render(view: ReactNode) {
  return renderView(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{view}</QueryClientProvider>)
}

describe('AiProviderKeysPage', () => {
  beforeEach(() => {
    api.get.mockReset().mockResolvedValue({ configured: {} })
    api.put.mockReset().mockResolvedValue({ configured: {} })
    api.delete.mockReset()
  })

  it('hosts account provider key management on its own page', () => {
    render(<AiProviderKeysPage />)

    expect(screen.getByRole('heading', { level: 1, name: 'AI providers' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Provider credentials' })).toBeInTheDocument()
    expect(screen.queryByText(/Bring your own keys/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('TypeSafe API key (Jev)')).toBeInTheDocument()
    expect(screen.getByLabelText('DeepSeek API key')).toBeInTheDocument()
    expect(screen.getByLabelText('OpenAI API key')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  it('saves all changed keys once from the shared page footer', async () => {
    let finishSave!: (value: { configured: Record<string, boolean> }) => void
    api.put.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishSave = resolve
        })
    )
    render(<AiProviderKeysPage />)

    await userEvent.type(screen.getByLabelText('TypeSafe API key (Jev)'), 'typesafe-secret')
    await userEvent.type(screen.getByLabelText('DeepSeek API key'), 'deepseek-secret')
    const saveButton = screen.getByRole('button', { name: 'Save changes' })
    expect(saveButton).toBeEnabled()

    await userEvent.click(saveButton)
    expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled()
    expect(saveButton).toHaveAttribute('aria-busy', 'true')
    await userEvent.click(saveButton)
    expect(api.put).toHaveBeenCalledTimes(1)
    await act(async () => finishSave({ configured: { typesafe: true } }))

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledTimes(2)
    })
    expect(api.put).toHaveBeenNthCalledWith(1, '/provider-credentials/typesafe', {
      apiKey: 'typesafe-secret',
    })
    expect(api.put).toHaveBeenNthCalledWith(2, '/provider-credentials/deepseek', {
      apiKey: 'deepseek-secret',
    })
    await waitFor(() => expect(saveButton).toHaveAttribute('aria-busy', 'false'))
    expect(screen.getByRole('button', { name: 'Save changes' })).toBe(saveButton)
  })

  it('renders the same user-scoped editor outside the desktop app', () => {
    render(<AiProviderKeysPage />)

    expect(screen.getByLabelText('TypeSafe API key (Jev)')).toBeInTheDocument()
    expect(screen.queryByText('Available in the desktop app')).not.toBeInTheDocument()
  })
})
