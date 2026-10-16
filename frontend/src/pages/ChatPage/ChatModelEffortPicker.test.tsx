import { fireEvent, render, screen } from '@testing-library/react'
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
  it('opens the composer picker with Control+Shift+M and restores focus on Escape', async () => {
    const user = userEvent.setup()
    const onModelChange = vi.fn()
    render(
      <MemoryRouter>
        <input aria-label="Draft" />
        <ChatModelEffortPicker
          model="deepseek-flash-effort-high"
          onModelChange={onModelChange}
          enableShortcut
        />
        <ChatModelEffortPicker
          model="deepseek-flash-effort-high"
          onModelChange={onModelChange}
          ariaLabel="Settings model"
        />
      </MemoryRouter>
    )
    const trigger = screen.getByRole('button', { name: 'Select model' })
    await user.hover(trigger)
    const tooltip = await screen.findByRole('tooltip')
    expect(tooltip).toHaveTextContent('⌃⇧M')
    expect(tooltip).toHaveTextContent('Select model and effort')
    expect(tooltip).not.toHaveTextContent('DeepSeek')
    expect(tooltip).not.toHaveTextContent('High')
    await user.click(screen.getByRole('textbox', { name: 'Draft' }))
    await user.keyboard('{Control>}{Shift>}M{/Shift}{/Control}')
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Settings model' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(onModelChange).not.toHaveBeenCalled()
    await user.keyboard('{Escape}')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger).toHaveFocus()
  })

  it.each([
    { enableShortcut: false, disabled: false, isComposing: false },
    { enableShortcut: true, disabled: true, isComposing: false },
    { enableShortcut: true, disabled: false, isComposing: true },
  ])('ignores the shortcut when unavailable or composing: %j', ({ isComposing, ...props }) => {
    render(
      <MemoryRouter>
        <ChatModelEffortPicker
          model="deepseek-flash-effort-high"
          onModelChange={vi.fn()}
          {...props}
        />
      </MemoryRouter>
    )
    fireEvent.keyDown(window, { key: 'M', ctrlKey: true, shiftKey: true, isComposing })
    expect(screen.getByRole('button', { name: 'Select model' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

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
    expect(screen.getByRole('button', { name: 'Select model' })).toHaveTextContent(
      'DeepSeek V4 Pro'
    )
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

it('keeps the model menu open after selection and dismisses only on Escape or outside interaction', async () => {
  const user = userEvent.setup()
  render(
    <MemoryRouter>
      <ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={vi.fn()} />
    </MemoryRouter>
  )
  const trigger = screen.getByRole('button', { name: 'Select model' })
  await user.click(trigger)
  await user.click(screen.getByRole('button', { name: 'EffortHigh' }))
  await user.click(screen.getByRole('button', { name: 'Max' }))
  expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await user.keyboard('{Escape}')
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
})
