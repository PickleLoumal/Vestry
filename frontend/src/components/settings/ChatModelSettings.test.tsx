import { CHAT_MODEL_PREFERENCES_KEY } from '@/pages/ChatPage/useChatModelPreferences'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatModelSettings } from './ChatModelSettings'

const credentials = vi.hoisted(() => ({
  data: { configured: { deepseek: true } },
  isFetching: false,
  isError: false,
  refetch: vi.fn().mockResolvedValue({ isError: false }),
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-a' } }),
}))
vi.mock('@/shared/api/generated/endpoints/provider-credentials/provider-credentials', () => ({
  useGetProviderCredentialStatusProviderCredentialsGet: () => credentials,
}))

beforeEach(() => {
  window.localStorage.clear()
  credentials.data.configured.deepseek = true
})
const mount = () =>
  render(
    <MemoryRouter>
      <ChatModelSettings />
    </MemoryRouter>
  )
const saved = () =>
  JSON.parse(window.localStorage.getItem(`${CHAT_MODEL_PREFERENCES_KEY}:user-a`) ?? '{}')

it('saves default model and supported effort, and enables a hidden model when made default', () => {
  mount()
  expect(screen.getAllByText('1M context')).toHaveLength(3)
  expect(screen.getAllByText('384K max output')).toHaveLength(3)
  expect(screen.getAllByText('Vision')).toHaveLength(2)
  fireEvent.click(
    screen.getByRole('switch', {
      name: 'Show DeepSeek V4 Pro in model picker',
    })
  )
  fireEvent.keyDown(screen.getByRole('slider', { name: 'Default effort' }), {
    key: 'ArrowRight',
  })
  fireEvent.click(screen.getByRole('button', { name: 'Default model' }))
  fireEvent.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
  fireEvent.click(screen.getByRole('button', { name: 'DeepSeek V4 Pro' }))
  expect(saved().defaultModeId).toBe('deepseek-v4-pro-effort-max')
  expect(saved().enabledModelKeys).toContain('deepseek-v4-pro')
  expect(screen.getAllByText('1M context')).toHaveLength(3)
  expect(screen.getAllByText('Vision')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'EffortMax' }))
  fireEvent.click(screen.getByRole('button', { name: 'Low' }))
  expect(saved().defaultModeId).toBe('deepseek-v4-pro-effort-low')
  expect(screen.getByRole('slider', { name: 'Default effort', hidden: true })).toHaveAttribute(
    'aria-valuetext',
    'Low'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Default model', hidden: true }))
  expect(
    screen.getByRole('switch', {
      name: 'Show DeepSeek V4 Pro in model picker',
    })
  ).toBeDisabled()
})

it('shows local capabilities immediately even with no API key or failed credential status', () => {
  credentials.data.configured.deepseek = false
  credentials.isError = true
  mount()
  expect(screen.getAllByText('1M context')).toHaveLength(3)
  expect(screen.getAllByText('384K max output')).toHaveLength(3)
  expect(screen.queryByText(/Loading model capabilities/)).not.toBeInTheDocument()
  credentials.isError = false
})

it('supports hiding, search, and adding models back to the picker', () => {
  mount()
  fireEvent.click(
    screen.getByRole('switch', {
      name: 'Show DeepSeek V4 Pro in model picker',
    })
  )
  expect(saved().enabledModelKeys).not.toContain('deepseek-v4-pro')
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search models' }), {
    target: { value: 'no match' },
  })
  expect(screen.getByText('No models match your search.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Clear search' }))
  fireEvent.click(screen.getByRole('button', { name: 'Add model' }))
  fireEvent.click(
    within(screen.getByRole('dialog')).getByRole('button', {
      name: 'Add DeepSeek V4 Pro',
    })
  )
  expect(saved().enabledModelKeys).toContain('deepseek-v4-pro')
  expect(screen.getByText('All supported models are already in your picker.')).toBeVisible()
})

it('keeps the default enabled and preserves API-key availability gates', () => {
  credentials.data.configured.deepseek = false
  mount()
  expect(
    screen.getByRole('switch', { name: 'Show DeepSeek V4.1 Flash in model picker' })
  ).toBeDisabled()
  fireEvent.click(screen.getByRole('switch', { name: 'Show DeepSeek V4 Pro in model picker' }))
  expect(saved().enabledModelKeys).toEqual(['deepseek-flash'])
  fireEvent.click(screen.getByRole('button', { name: 'Default model' }))
  fireEvent.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
  expect(screen.getByRole('button', { name: 'DeepSeek V4 Pro' })).toBeDisabled()
})
