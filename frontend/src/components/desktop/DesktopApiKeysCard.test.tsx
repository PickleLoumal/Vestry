import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}))

vi.mock('@/lib/userClient', () => ({ userClient: api }))

import { DesktopApiKeysCard } from './DesktopApiKeysCard'

describe('DesktopApiKeysCard', () => {
  it('shows the current user Z.ai key status in every runtime', async () => {
    api.get.mockResolvedValue({ configured: { glm: true } })

    render(<DesktopApiKeysCard />)

    const field = screen.getByLabelText('Z.ai API key')
    expect(field).toBeInTheDocument()
    await waitFor(() => {
      expect(field).toHaveAttribute('placeholder', '••••••••')
    })
    expect(screen.getByLabelText('Saved')).toBeInTheDocument()
    expect(screen.queryByText('Configured')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove saved key' })).toBeInTheDocument()
  })
})
