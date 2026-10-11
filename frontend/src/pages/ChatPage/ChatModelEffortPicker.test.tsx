import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { ChatModelEffortPicker } from './ChatModelEffortPicker'
import { CHAT_MODEL_PROVIDERS } from './chatModelSelection'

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
  it('keeps a hidden active model labeled correctly while excluding it from future choices', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <ChatModelEffortPicker
          model="deepseek-v4-pro-effort-max"
          providers={[CHAT_MODEL_PROVIDERS[0]]}
          onModelChange={vi.fn()}
        />
      </MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Select model' })).toHaveTextContent('DeepSeek V4 Pro')
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4 Pro' }))
    expect(screen.queryByRole('button', { name: 'DeepSeek V4 Pro' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'DeepSeek V4.1 Flash' })).toBeInTheDocument()
  })
  it('disables models without provider credentials without rendering status text', async () => {
    const onModelChange = vi.fn()
    const user = userEvent.setup()

    render(
      <MemoryRouter>
        <ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />
      </MemoryRouter>
    )

    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))

    const unavailableModel = screen.getByRole('button', {
      name: 'DeepSeek V4.1 Flash',
    })
    expect(unavailableModel).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'GLM 5.2' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Qwen 3.6 27B' })).not.toBeInTheDocument()
    expect(screen.queryByText('No API key')).not.toBeInTheDocument()

    await user.click(unavailableModel)
    expect(onModelChange).not.toHaveBeenCalled()
  })
})
