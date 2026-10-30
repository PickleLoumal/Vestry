import { useUserAuth } from '@/contexts/UserAuthContext'
import { UserApiError, userClient } from '@/lib/userClient'
import { useQuery } from '@tanstack/react-query'

export type {
  ChatGPTProfileStatus as ChatGPTProfile,
  ChatGPTConnectionStatus as ChatGPTConnection,
  ChatGPTModelCatalog,
} from '@/shared/api/generated/model'
import type { ChatGPTConnectionStatus, ChatGPTModelCatalog } from '@/shared/api/generated/model'

export const CHATGPT_USAGE_URL = 'https://chatgpt.com/settings/usage'

export function useChatGPTConnection() {
  const { me } = useUserAuth()
  return useQuery({
    queryKey: ['chatgpt', me?.id, 'connection'],
    enabled: Boolean(me?.id),
    queryFn: ({ signal }) => userClient.get<ChatGPTConnectionStatus>('/chatgpt', { signal }),
    staleTime: 15_000,
  })
}

export function useChatGPTModels() {
  const { me } = useUserAuth()
  const connection = useChatGPTConnection()
  const profileId = connection.data?.active_profile_id
  const active = connection.data?.profiles.find((profile) => profile.id === profileId)
  return useQuery({
    queryKey: ['chatgpt', me?.id, 'models', profileId],
    enabled: Boolean(connection.data?.available && active?.sharing),
    queryFn: ({ signal }) => userClient.get<ChatGPTModelCatalog>('/chatgpt/models', { signal }),
    staleTime: 60_000,
    retry: (count, error) => !(error instanceof UserApiError && error.status === 409) && count < 1,
  })
}

const ERRORS: Record<string, string> = {
  access_denied: 'Sign-in was declined. You can try again.',
  login_expired: 'Sign-in expired. Start again to get a new link.',
  login_not_found: 'This sign-in session is no longer available. Start again.',
  account_mismatch: 'This is a different ChatGPT account. Use Add account to connect it.',
  plan_usage_not_authorized: 'Allow ChatGPT plan usage to use your subscription in Vestry.',
  consent_required: 'Reconnect and allow ChatGPT plan usage.',
  reauth_required: 'Reconnect this ChatGPT account to continue.',
  invalid_grant: 'This connection has expired. Reconnect your ChatGPT account.',
  refresh_token_expired: 'This connection has expired. Reconnect your ChatGPT account.',
  refresh_token_reused: 'This connection is no longer valid. Reconnect your ChatGPT account.',
  refresh_token_invalidated: 'This connection was revoked. Reconnect your ChatGPT account.',
  refresh_token_too_early: 'ChatGPT cannot renew this connection yet. Please try again shortly.',
  subscription_sharing_usage_limit_exceeded:
    'Your ChatGPT plan usage limit has been reached. Check usage in ChatGPT settings.',
  subscription_sharing_usage_unavailable:
    'ChatGPT plan usage is currently unavailable. Check your ChatGPT plan and try again.',
  identity_verification_unavailable:
    'ChatGPT identity verification is temporarily unavailable. Try reconnecting shortly.',
  network_error: 'Could not reach ChatGPT. Check your connection and try again.',
  callback_unavailable:
    'Vestry could not open the local sign-in callback. Allow local network access and try again.',
  local_runtime_required: 'ChatGPT sign-in is available in the Vestry desktop app.',
  secure_storage_unavailable:
    'Unlock your system keychain and restart Vestry to connect ChatGPT. OpenAI API keys remain available.',
  stored_credentials_unavailable:
    'The system keychain could not unlock your saved ChatGPT connections. Restore the original keychain and restart Vestry. Your saved connections have been preserved.',
  stored_credentials_invalid:
    'Your saved ChatGPT connection data could not be read. Restore a working backup before reconnecting. Your saved connections have been preserved.',
}

export function chatGPTErrorMessage(error: unknown): string {
  let code = typeof error === 'string' ? error : undefined
  if (error instanceof UserApiError && error.body && typeof error.body === 'object') {
    const detail = (error.body as { detail?: { code?: unknown } }).detail
    if (detail && typeof detail.code === 'string') code = detail.code
  }
  return (code && ERRORS[code]) || 'Could not complete the ChatGPT connection. Please try again.'
}
