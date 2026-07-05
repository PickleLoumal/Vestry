import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { DesktopApiKeysCard } from './DesktopApiKeysCard'

function installDesktopBridge(status: Record<string, boolean>) {
  Object.defineProperty(window, 'vestryDesktop', {
    configurable: true,
    value: {
      getAppInfo: vi.fn(),
      getBackendStatus: vi.fn(),
      restartBackend: vi.fn(),
      onBackendEvent: vi.fn(),
      getSecretsStatus: vi.fn().mockResolvedValue(status),
      setSecret: vi.fn(),
      clearSecret: vi.fn(),
      getLicenseStatus: vi.fn(),
      validateLicense: vi.fn(),
    },
  })
}

describe('DesktopApiKeysCard', () => {
  afterEach(() => {
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('shows the Z.ai key field from desktop secret status', async () => {
    installDesktopBridge({ ZAI_API_KEY: true })

    render(<DesktopApiKeysCard />)

    expect(screen.getByLabelText('Z.ai API key')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByText('Enables the GLM 5.2 chat provider.')).toBeInTheDocument()
    })
    const fieldRow = screen.getByLabelText('Z.ai API key').closest('.grid')
    expect(fieldRow).toHaveTextContent('Configured')
  })
})
