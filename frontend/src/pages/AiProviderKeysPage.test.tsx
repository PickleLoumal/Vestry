import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AiProviderKeysPage } from './AiProviderKeysPage'

function installDesktopBridge() {
  const bridge = {
    getAppInfo: vi.fn(),
    getBackendStatus: vi.fn(),
    restartBackend: vi.fn().mockResolvedValue(undefined),
    onBackendEvent: vi.fn(),
    getSecretsStatus: vi.fn().mockResolvedValue({}),
    setSecret: vi.fn().mockResolvedValue({ XAI_API_KEY: true, GEMINI_API_KEY: true }),
    clearSecret: vi.fn(),
    getLicenseStatus: vi.fn(),
    validateLicense: vi.fn(),
  }
  Object.defineProperty(window, 'vestryDesktop', {
    configurable: true,
    value: bridge,
  })
  return bridge
}

describe('AiProviderKeysPage', () => {
  afterEach(() => {
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('hosts desktop provider key management on its own page', () => {
    installDesktopBridge()

    render(<AiProviderKeysPage />)

    expect(screen.getByRole('heading', { level: 1, name: 'AI provider keys' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Provider credentials' })).toBeInTheDocument()
    expect(screen.queryByText(/Bring your own keys/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('xAI API key')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  it('saves all changed keys once from the shared page footer', async () => {
    const bridge = installDesktopBridge()

    render(<AiProviderKeysPage />)

    await userEvent.type(screen.getByLabelText('xAI API key'), 'xai-secret')
    await userEvent.type(screen.getByLabelText('Google Gemini API key'), 'gemini-secret')
    const saveButton = screen.getByRole('button', { name: 'Save changes' })
    expect(saveButton).toBeEnabled()

    await userEvent.click(saveButton)

    await waitFor(() => {
      expect(bridge.setSecret).toHaveBeenCalledTimes(2)
      expect(bridge.restartBackend).toHaveBeenCalledTimes(1)
    })
    expect(bridge.setSecret).toHaveBeenNthCalledWith(1, 'XAI_API_KEY', 'xai-secret')
    expect(bridge.setSecret).toHaveBeenNthCalledWith(2, 'GEMINI_API_KEY', 'gemini-secret')
  })

  it('explains desktop availability outside the desktop app', () => {
    render(<AiProviderKeysPage />)

    expect(
      screen.getByRole('heading', { name: 'Available in the desktop app' })
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('xAI API key')).not.toBeInTheDocument()
  })
})
