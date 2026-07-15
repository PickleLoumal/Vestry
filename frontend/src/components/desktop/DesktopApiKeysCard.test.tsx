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

    const field = screen.getByLabelText('Z.ai API key')
    expect(field).toBeInTheDocument()
    await waitFor(() => {
      expect(field).toHaveAttribute('placeholder', '••••••••')
    })
    expect(screen.getByLabelText('Saved')).toBeInTheDocument()
    expect(screen.queryByText('Configured')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove' })).not.toBeInTheDocument()
  })
})
