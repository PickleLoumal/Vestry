import { CHAT_MODEL_PREFERENCES_KEY } from '@/pages/ChatPage/useChatModelPreferences'
import { fireEvent, render, screen } from '@testing-library/react'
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
vi.mock('@/components/settings/useChatGPTConnection', () => ({
  CHATGPT_USAGE_URL: 'https://chatgpt.com/settings/usage',
  useChatGPTModels: () => ({ data: undefined, isStale: false }),
  chatGPTErrorMessage: () => 'Connection unavailable',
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

it('saves default model and supported effort', () => {
  mount()
  fireEvent.keyDown(screen.getByRole('slider', { name: 'Default effort' }), {
    key: 'ArrowRight',
  })
  fireEvent.click(screen.getByRole('button', { name: 'Default model' }))
  fireEvent.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
  fireEvent.click(screen.getByRole('button', { name: 'DeepSeek V4 Pro' }))
  expect(saved().defaultModeId).toBe('deepseek-v4-pro-effort-max')
  expect(saved()).not.toHaveProperty('enabledModelKeys')
  fireEvent.click(screen.getByRole('button', { name: 'EffortMax' }))
  fireEvent.click(screen.getByRole('button', { name: 'Low' }))
  expect(saved().defaultModeId).toBe('deepseek-v4-pro-effort-low')
  expect(screen.getByRole('slider', { name: 'Default effort', hidden: true })).toHaveAttribute(
    'aria-valuetext',
    'Low'
  )

})

it('saves the default model without an API-key availability preflight', () => {
  credentials.data.configured.deepseek = false
  mount()
  fireEvent.click(screen.getByRole('button', { name: 'Default model' }))
  fireEvent.click(screen.getByRole('button', { name: 'ModelDeepSeek V4.1 Flash' }))
  fireEvent.click(screen.getByRole('button', { name: 'DeepSeek V4 Pro' }))
  expect(saved().defaultModeId).toBe('deepseek-v4-pro-effort-high')
})
