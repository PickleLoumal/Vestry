import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { ChatModelEffortPicker } from './ChatModelEffortPicker'

const credentialStatus = vi.hoisted(() => ({
  data: {
    configured: {
      glm: true,
      deepseek: false,
      qwen: false,
    },
  },
  isStale: false,
  refetch: vi.fn(),
}))

vi.mock('@/shared/api/generated/endpoints/provider-credentials/provider-credentials', () => ({
  useGetProviderCredentialStatusProviderCredentialsGet: () => credentialStatus,
}))

describe('ChatModelEffortPicker', () => {
  it('disables models without provider credentials without rendering status text', async () => {
    const onModelChange = vi.fn()
    const user = userEvent.setup()

    render(
      <MemoryRouter>
        <ChatModelEffortPicker model="glm-5.2-effort-high" onModelChange={onModelChange} />
      </MemoryRouter>
    )

    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelGLM 5.2' }))

    const unavailableModel = screen.getByRole('button', {
      name: 'DeepSeek V4 Flash Vision',
    })
    expect(unavailableModel).toBeDisabled()
    expect(screen.queryByText('No API key')).not.toBeInTheDocument()

    await user.click(unavailableModel)
    expect(onModelChange).not.toHaveBeenCalled()
  })
})
