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
    expect(screen.queryByLabelText('Z.ai API key')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(field).toHaveAttribute('placeholder', '••••••••')
    })
    expect(screen.getByLabelText('Saved')).toBeInTheDocument()
    expect(screen.queryByText('Configured')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove saved key' })).toBeInTheDocument()
  })
})
