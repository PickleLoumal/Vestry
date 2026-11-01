import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChatModelEffortPicker } from './ChatModelEffortPicker'
import { CHAT_MODEL_PROVIDERS } from './chatModelSelection'

const credentialQuery = vi.hoisted(() => vi.fn())
const catalogQuery = vi.hoisted(() => vi.fn())
const chatGPTModels = vi.hoisted(() => ({
  data: {
    models: [{ id: 'gpt-6.1-sol' }] as Array<{
      id: string
      label?: string
      efforts?: string[]
      context_window?: number | null
      max_output_tokens?: number | null
    }>,
  },
  isStale: false,
  isError: false,
  refetch: vi.fn(),
}))

beforeEach(() => {
  catalogQuery.mockReset().mockImplementation(() => chatGPTModels)
  credentialQuery.mockReset().mockReturnValue({ data: undefined, isStale: true, refetch: vi.fn() })
  chatGPTModels.isStale = false
  chatGPTModels.isError = false
  chatGPTModels.refetch.mockClear()
  chatGPTModels.data.models = [{ id: 'gpt-6.1-sol' }]
})

vi.mock('@/shared/api/generated/endpoints/provider-credentials/provider-credentials', () => ({
  useGetProviderCredentialStatusProviderCredentialsGet: credentialQuery,
}))

vi.mock('@/components/settings/useChatGPTConnection', () => ({
  CHATGPT_USAGE_URL: 'https://chatgpt.com/settings/usage',
  useChatGPTModels: catalogQuery,
  chatGPTErrorMessage: () => 'Connection unavailable',
}))

describe('ChatModelEffortPicker', () => {
  it('shows each GPT once and prefers subscription for new model selections', async () => {
    const user = userEvent.setup()
    const onModelChange = vi.fn()
    render(
      <MemoryRouter>
        <ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />
      </MemoryRouter>
    )
    const trigger = screen.getByRole('button', { name: 'Select model' })
    await user.click(trigger)
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    for (const label of ['GPT-6.1 Sol', 'GPT-6.1 Terra']) {
      expect(screen.getAllByRole('button', { name: label, exact: true })).toHaveLength(1)
      expect(screen.getByRole('button', { name: label, exact: true })).toBeEnabled()
    }
    expect(
      screen.queryByRole('button', { name: 'GPT-6 Astra', exact: true })
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/· (API|ChatGPT)/)).not.toBeInTheDocument()
    expect(screen.queryByText('Manage AI connections in Settings')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Sol', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('chatgpt:gpt-6.1-sol:effort:high')
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Terra', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('openai:gpt-6.1-terra:effort:high')
  })

  it.each(['openai', 'chatgpt'])(
    'keeps the active %s credential when both sources are available',
    async (provider) => {
      const user = userEvent.setup()
      const onModelChange = vi.fn()
      render(
        <ChatModelEffortPicker
          model={`${provider}:gpt-6.1-sol:effort:medium`}
          onModelChange={onModelChange}
        />
      )
      expect(onModelChange).not.toHaveBeenCalled()
      const trigger = screen.getByRole('button', { name: 'Select model' })
      expect(trigger).toHaveTextContent('GPT-6.1 Sol')
      expect(trigger).not.toHaveTextContent('·')
      await user.click(trigger)
      await user.click(screen.getByRole('button', { name: 'ModelGPT-6.1 Sol' }))
      await user.click(screen.getByRole('button', { name: 'GPT-6.1 Sol', exact: true }))
      expect(onModelChange).toHaveBeenLastCalledWith(`${provider}:gpt-6.1-sol:effort:medium`)
    }
  )

  it('does not switch an unavailable active subscription to a paid API key', async () => {
    chatGPTModels.data.models = []
    const user = userEvent.setup()
    const onModelChange = vi.fn()
    render(
      <ChatModelEffortPicker
        model="chatgpt:gpt-6.1-sol:effort:medium"
        onModelChange={onModelChange}
      />
    )
    expect(screen.getByText('Using ChatGPT plan')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelGPT-6.1 Sol' }))
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Sol', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('chatgpt:gpt-6.1-sol:effort:medium')
  })

  it('keeps API model choices selectable while subscription discovery supplies preferred routing', async () => {
    const user = userEvent.setup()
    const onModelChange = vi.fn()
    render(
      <ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />
    )
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    expect(screen.getByRole('button', { name: 'GPT-6.1 Sol', exact: true })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'GPT-6.1 Terra', exact: true })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Sol', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('chatgpt:gpt-6.1-sol:effort:high')
  })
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
  it('selects models immediately without a credential preflight', async () => {
    const onModelChange = vi.fn()
    const user = userEvent.setup()

    render(
      <MemoryRouter>
        <ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />
      </MemoryRouter>
    )

    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))

    const modelOption = screen.getByRole('button', {
      name: 'DeepSeek V4.1 Flash',
    })
    expect(modelOption).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'GLM 5.2' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Qwen 3.6 27B' })).not.toBeInTheDocument()
    expect(screen.queryByText('No API key')).not.toBeInTheDocument()

    await user.click(modelOption)
    expect(onModelChange).toHaveBeenCalledWith('deepseek-flash-effort-high')
    expect(credentialQuery).not.toHaveBeenCalled()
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

it('selects a subscription model outside the API list using account effort levels', async () => {
  chatGPTModels.data.models = [
    {
      id: 'account-model',
      label: 'Account Extra',
      efforts: ['low', 'ultra'],
      context_window: 500000,
      max_output_tokens: null,
    },
  ]
  const user = userEvent.setup()
  const onModelChange = vi.fn()
  render(<ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />)
  await user.click(screen.getByRole('button', { name: 'Select model' }))
  await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
  await user.click(screen.getByRole('button', { name: 'Account Extra', exact: true }))
  expect(onModelChange).toHaveBeenCalledWith('chatgpt:account-model:effort:low')
})

it.each(['pending', 'error', 'empty'] as const)(
  'keeps the full API catalog selectable when subscription discovery is %s',
  async (state) => {
    if (state === 'empty') chatGPTModels.data.models = []
    else catalogQuery.mockImplementation(() => ({ ...chatGPTModels, data: undefined }))
    chatGPTModels.isError = state === 'error'
    chatGPTModels.isStale = true
    const user = userEvent.setup()
    const onModelChange = vi.fn()
    render(<ChatModelEffortPicker model="deepseek-flash-effort-high" onModelChange={onModelChange} />)
    await user.click(screen.getByRole('button', { name: 'Select model' }))
    await user.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
    for (const label of ['DeepSeek V4.1 Flash', 'DeepSeek V4 Pro', 'GPT-6.1 Sol', 'GPT-6.1 Terra']) {
      expect(screen.getByRole('button', { name: label, exact: true })).toBeEnabled()
    }
    await user.click(screen.getByRole('button', { name: 'GPT-6.1 Terra', exact: true }))
    expect(onModelChange).toHaveBeenLastCalledWith('openai:gpt-6.1-terra:effort:high')
    expect(credentialQuery).not.toHaveBeenCalled()
    expect(chatGPTModels.refetch).not.toHaveBeenCalled()
  }
)
