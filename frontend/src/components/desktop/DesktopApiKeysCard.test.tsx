import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import userEvent from '@testing-library/user-event'

const toast = vi.hoisted(() => ({ error: vi.fn(), dismiss: vi.fn() }))
vi.mock('sonner', () => ({ toast }))

const api = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('@/lib/userClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/userClient')>()),
  userClient: api,
}))

import { DesktopApiKeysCard } from './DesktopApiKeysCard'
import { UserApiError } from '@/lib/userClient'

describe('DesktopApiKeysCard', () => {
  beforeEach(() => {
    toast.error.mockReset()
    toast.dismiss.mockReset()
    api.get.mockReset().mockResolvedValue({ configured: {} })
    api.put.mockReset()
    api.delete.mockReset()
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener() {},
      removeEventListener() {},
    }))
  })

  it('verifies and saves Jev as an actor-owned TypeSafe key', async () => {
    const user = userEvent.setup()
    api.put.mockResolvedValue({ configured: { typesafe: true } })
    render(<DesktopApiKeysCard />)
    const field = screen.getByLabelText('TypeSafe API key (Jev)')
    await user.type(field, 'fake-typesafe-key')
    fireEvent.submit(field.closest('form')!)
    await waitFor(() =>
      expect(api.put).toHaveBeenCalledWith('/provider-credentials/typesafe', {
        apiKey: 'fake-typesafe-key',
      })
    )
    await waitFor(() => expect(field).toHaveValue(''))
    expect(field).toHaveAttribute('type', 'password')
  })

  it('keeps failed keys editable and retries only unsaved keys before continuing', async () => {
    const user = userEvent.setup()
    const onContinue = vi.fn()
    api.put
      .mockResolvedValueOnce({ configured: { glm: true } })
      .mockRejectedValueOnce(new Error('private upstream details'))
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={onContinue} />)
    expect(screen.queryByLabelText('xAI API key')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Google Gemini API key')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('GLM API key'), 'fake-glm-key')
    await user.type(screen.getByLabelText('DeepSeek API key'), 'fake-deepseek-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringContaining('API key verification failed'),
        expect.objectContaining({
          description: expect.stringContaining('This key could not be saved'),
          position: 'top-center',
        })
      )
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByLabelText('DeepSeek API key')).toHaveAccessibleDescription(
      'This key could not be saved. Try again.'
    )
    expect(screen.getByLabelText('GLM API key')).toHaveValue('')
    expect(screen.getByLabelText('DeepSeek API key')).toHaveValue('fake-deepseek-key')
    expect(onContinue).not.toHaveBeenCalled()
    api.put.mockResolvedValueOnce({ configured: { glm: true, deepseek: true } })
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() => expect(onContinue).toHaveBeenCalledOnce())
    expect(api.put.mock.calls.map(([path]) => path)).toEqual([
      '/provider-credentials/glm',
      '/provider-credentials/deepseek',
      '/provider-credentials/deepseek',
    ])
  })

  it('retains saved status if checkpointing fails and retries navigation without resaving', async () => {
    const user = userEvent.setup()
    api.put.mockResolvedValue({ configured: { deepseek: true } })
    const onContinue = vi
      .fn()
      .mockRejectedValueOnce(new Error('checkpoint unavailable'))
      .mockResolvedValue(undefined)
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={onContinue} />)
    await user.type(screen.getByLabelText('DeepSeek API key'), 'fake-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Your progress could not be saved')
    expect(screen.getByLabelText('DeepSeek API key')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() => expect(onContinue).toHaveBeenCalledTimes(2))
    expect(api.put).toHaveBeenCalledOnce()
  })

  it('shows verification progress, blocks duplicate submissions, and retains a rejected replacement', async () => {
    const user = userEvent.setup()
    api.get.mockResolvedValue({ configured: { glm: true } })
    let rejectVerification!: (reason: unknown) => void
    api.put.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectVerification = reject
        })
    )
    const onContinue = vi.fn()
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={onContinue} />)
    const input = screen.getByLabelText('GLM API key')
    await waitFor(() => expect(input).toHaveAttribute('placeholder', '••••••••'))
    await user.type(input, 'fake-replacement-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByRole('status', { name: 'Verifying key' })).toBeInTheDocument()
    expect(input).toBeDisabled()
    const submit = screen.getByRole('button', { name: 'Verifying…' })
    expect(submit).toBeDisabled()
    await user.click(submit)
    expect(api.put).toHaveBeenCalledOnce()
    rejectVerification(
      new UserApiError(422, 'unsafe upstream key echo', {
        detail: { code: 'invalid_key', retryable: false },
      })
    )
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringContaining('API key verification failed'),
        expect.objectContaining({
          description: expect.stringContaining('This API key was not accepted'),
          position: 'top-center',
        })
      )
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('unsafe upstream key echo')).not.toBeInTheDocument()
    expect(input).toHaveValue('fake-replacement-key')
    expect(input).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Remove saved key' })).not.toBeInTheDocument()
    expect(onContinue).not.toHaveBeenCalled()
    expect(api.delete).not.toHaveBeenCalled()
  })

  it('explains a temporary verification failure without calling the key invalid', async () => {
    const user = userEvent.setup()
    api.put.mockRejectedValue(
      new UserApiError(503, 'private upstream details', {
        detail: { code: 'verification_timeout', retryable: true },
      })
    )
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={vi.fn()} />)
    await user.type(screen.getByLabelText('Voyage API key'), 'fake-voyage-key')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        expect.stringContaining('API key verification failed'),
        expect.objectContaining({
          description: expect.stringContaining('Verification timed out'),
          position: 'top-center',
        })
      )
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Voyage API key')).toHaveValue('fake-voyage-key')
  })

  it('verifies on blur and Continue awaits the same request without sending the key twice', async () => {
    const user = userEvent.setup()
    let resolveVerification!: (value: unknown) => void
    api.put.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveVerification = resolve
        })
    )
    const onContinue = vi.fn()
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={onContinue} />)
    await user.type(screen.getByLabelText('GLM API key'), 'fake-key')
    expect(api.put).not.toHaveBeenCalled()
    await user.tab()
    expect(api.put).toHaveBeenCalledOnce()
    expect(screen.getByLabelText('DeepSeek API key')).toHaveFocus()
    expect(screen.getByRole('status', { name: 'Verifying key' })).toBeInTheDocument()
    expect(onContinue).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(onContinue).not.toHaveBeenCalled()
    resolveVerification({ configured: { glm: true } })
    await waitFor(() => expect(onContinue).toHaveBeenCalledOnce())
    expect(api.put).toHaveBeenCalledOnce()
    expect(screen.getByLabelText('Verified and saved')).toBeInTheDocument()
  })

  it('does not verify when the user leaves via Set up later', async () => {
    const user = userEvent.setup()
    const onContinue = vi.fn()
    render(<DesktopApiKeysCard appearance="onboarding" onContinue={onContinue} />)
    await user.type(screen.getByLabelText('GLM API key'), 'fake-key')
    await user.click(screen.getByRole('button', { name: 'Set up later' }))
    await waitFor(() => expect(onContinue).toHaveBeenCalledOnce())
    expect(api.put).not.toHaveBeenCalled()
  })

  it('exposes every locally executed provider key', async () => {
    api.get.mockResolvedValue({
      configured: {
        xai: true,
        gemini: false,
        glm: false,
        deepseek: false,
        voyage: false,
        qwen: false,
      },
    })

    render(<DesktopApiKeysCard />)

    const field = screen.getByLabelText('xAI API key')
    expect(field).toBeInTheDocument()
    expect(screen.getByLabelText('Google Gemini API key')).toBeInTheDocument()
    expect(screen.getByLabelText('GLM API key')).toBeInTheDocument()
    expect(screen.getByLabelText('DeepSeek API key')).toBeInTheDocument()
    expect(screen.getByLabelText('Voyage API key')).toBeInTheDocument()
    expect(screen.getByLabelText('Qwen API key')).toBeInTheDocument()
    expect(screen.getByLabelText('TypeSafe API key (Jev)')).toBeInTheDocument()
    expect(screen.queryByLabelText('Z.ai API key')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(field).toHaveAttribute('placeholder', '••••••••')
    })
    expect(screen.getByLabelText('Saved')).toBeInTheDocument()
    expect(screen.queryByText('Configured')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove saved key' })).toBeInTheDocument()
  })
})
