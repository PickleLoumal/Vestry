import { useNavigationState } from '@/components/layout/NavigationState'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getGetProviderCredentialStatusProviderCredentialsGetQueryKey } from '@/shared/api/generated/endpoints/provider-credentials/provider-credentials'
import { Input } from '@/components/ui/Input'
import deepseekIconUrl from '@/assets/icons/deepseek.svg'
import typesafeIconUrl from '@/assets/icons/typesafe.svg'
import openaiIconUrl from '@/assets/icons/openai.svg'
import { Button } from '@/components/ui/Button'
import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { cn } from '@/lib/utils'
import { motion, useAnimationControls, useReducedMotion } from 'framer-motion'
import { UserApiError, userClient } from '@/lib/userClient'
import { CancelCircleIcon, InformationCircleIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { toast } from 'sonner'
import { type FormEvent, useEffect, useRef, useState } from 'react'

/** Write-only BYOK management for locally executed AI providers. */

const KEY_FIELDS = [
  { name: 'typesafe', label: 'TypeSafe API key (Jev)' },
  { name: 'deepseek', label: 'DeepSeek API key' },
  { name: 'openai', label: 'OpenAI API key' },
] as const

const PROVIDER_LOGOS: Record<(typeof KEY_FIELDS)[number]['name'], string> = {
  typesafe: typesafeIconUrl,
  deepseek: deepseekIconUrl,
  openai: openaiIconUrl,
}

export const DESKTOP_API_KEYS_FORM_ID = 'desktop-api-keys-form'

export type DesktopApiKeysSaveState = {
  hasChanges: boolean
  isSaving: boolean
}

type CredentialStatusResponse = { configured: Record<string, boolean> }

const VERIFICATION_ERRORS: Record<string, string> = {
  invalid_key: 'This API key was not accepted. Check it and try again.',
  invalid_key_format: 'Enter a valid API key without spaces or line breaks.',
  insufficient_credit: 'The provider reports insufficient credit or an expired plan.',
  access_denied: 'Access was denied. Check this key’s permissions, endpoint, or IP restrictions.',
  quota_exceeded: 'Your provider quota is exhausted. Try again after it resets.',
  rate_limited: 'The provider is rate limiting requests. Wait a moment and try again.',
  provider_unavailable: 'The provider is temporarily unavailable. Try again later.',
  verification_timeout: 'Verification timed out. Check your connection and try again.',
  network_error: 'Could not reach the provider. Check your connection and try again.',
  verification_unavailable:
    'Could not verify this key with the configured provider. Try again later.',
}

function credentialErrorMessage(error: unknown): string {
  if (error instanceof UserApiError && typeof error.body === 'object' && error.body !== null) {
    const detail = (error.body as { detail?: unknown }).detail
    if (typeof detail === 'object' && detail !== null && 'code' in detail) {
      const code = detail.code
      if (typeof code === 'string' && Object.hasOwn(VERIFICATION_ERRORS, code))
        return VERIFICATION_ERRORS[code]
    }
  }
  return 'This key could not be saved. Try again.'
}

export function DesktopApiKeysCard({
  onSaveStateChange,
  appearance = 'settings',
  onContinue,
  onBack,
}: {
  onSaveStateChange?: (state: DesktopApiKeysSaveState) => void
  appearance?: 'settings' | 'onboarding'
  onContinue?: () => void | Promise<void>
  onBack?: () => void | Promise<void>
}) {
  const onboarding = appearance === 'onboarding'
  const fields = onboarding ? KEY_FIELDS.filter((field) => field.name !== 'openai') : KEY_FIELDS
  const reduceMotion = useReducedMotion()
  const submitShake = useAnimationControls()
  const submitting = useRef(false)
  const pendingVerifications = useRef(new Map<string, Promise<boolean>>())
  const [verifying, setVerifying] = useState<Record<string, boolean>>({})
  const queryClient = useQueryClient()
  const statusKey = getGetProviderCredentialStatusProviderCredentialsGetQueryKey()
  const statusQuery = useQuery({
    queryKey: statusKey,
    queryFn: () => userClient.get<CredentialStatusResponse>('/provider-credentials'),
    staleTime: 15_000,
  })
  const status = statusQuery.data?.configured ?? {}
  const [drafts, setDrafts] = useNavigationState<Record<string, string>>(`providerKeys:${appearance}:drafts`, {})
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [verifiedKeys, setVerifiedKeys] = useState<Record<string, boolean>>({})
  const hasChanges = fields.some((field) => Boolean((drafts[field.name] ?? '').trim()))
  const isSaving = busyKey !== null
  const isVerifying = Object.values(verifying).some(Boolean)

  useEffect(() => {
    onSaveStateChange?.({ hasChanges, isSaving: isSaving || isVerifying })
  }, [hasChanges, isSaving, isVerifying, onSaveStateChange])

  function shake() {
    if (reduceMotion) return
    submitShake.stop()
    submitShake.set({ x: 0 })
    void submitShake.start({
      x: [0, -5, 5, -4, 4, -2, 2, 0],
      transition: { duration: 0.36, ease: 'easeInOut' },
    })
  }

  function verifyAndSave(provider: string, value: string): Promise<boolean> {
    const pending = pendingVerifications.current.get(provider)
    if (pending) return pending
    if (onboarding) toast.dismiss(`api-key-error-${provider}`)
    setVerifying((current) => ({ ...current, [provider]: true }))
    setFieldErrors((current) => ({ ...current, [provider]: '' }))
    const request = (async () => {
      try {
        const response = await userClient.put<CredentialStatusResponse>(
          `/provider-credentials/${provider}`,
          { apiKey: value }
        )
        await queryClient.cancelQueries({ queryKey: statusKey })
        queryClient.setQueryData<CredentialStatusResponse>(statusKey, (current) => ({
          configured: { ...current?.configured, ...response.configured },
        }))
        setVerifiedKeys((current) => ({ ...current, [provider]: true }))
        setDrafts((current) => ({ ...current, [provider]: '' }))
        return true
      } catch (error) {
        const description = credentialErrorMessage(error)
        setFieldErrors((current) => ({ ...current, [provider]: description }))
        if (onboarding) {
          toast.error(
            `${KEY_FIELDS.find((field) => field.name === provider)?.label} verification failed`,
            {
              id: `api-key-error-${provider}`,
              description,
              position: 'top-center',
              classNames: { icon: 'self-start !mt-0.5 !text-red-ink' },
            }
          )
        }
        return false
      } finally {
        pendingVerifications.current.delete(provider)
        setVerifying((current) => ({ ...current, [provider]: false }))
      }
    })()
    pendingVerifications.current.set(provider, request)
    return request
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    const pendingKeys = fields.flatMap((field) => {
      const value = (drafts[field.name] ?? '').trim()
      return value ? [{ name: field.name, value }] : []
    })
    if (onboarding) {
      const missingKeys = fields.filter(
        (field) => !status[field.name] && !pendingKeys.some((key) => key.name === field.name)
      )
      if (missingKeys.length > 0) {
        setFieldErrors(
          Object.fromEntries(missingKeys.map((field) => [field.name, 'Enter an API key.']))
        )
        setError('Configure both API keys before continuing.')
        shake()
        return
      }
    }
    if (pendingKeys.length === 0 && !onContinue) return
    submitting.current = true
    setBusyKey('all')
    setMessage(null)
    setError(null)
    setFieldErrors({})
    try {
      for (const key of pendingKeys) {
        if (!(await verifyAndSave(key.name, key.value))) {
          shake()
          return
        }
      }
      setBusyKey('continue')
      if (onContinue) await onContinue()
      else
        setMessage(
          pendingKeys.length === 1 ? 'Key verified and saved.' : 'Keys verified and saved.'
        )
    } catch {
      setError('Your progress could not be saved. Try again.')
      shake()
    } finally {
      submitting.current = false
      setBusyKey(null)
    }
  }

  async function handleClear(provider: string) {
    setBusyKey(provider)
    setMessage(null)
    setError(null)
    try {
      await userClient.delete(`/provider-credentials/${provider}`)
      await queryClient.cancelQueries({ queryKey: statusKey })
      queryClient.setQueryData<CredentialStatusResponse>(statusKey, (current) => ({
        configured: { ...current?.configured, [provider]: false },
      }))
      await queryClient.invalidateQueries({ queryKey: statusKey })
      setMessage('Key removed from your account.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove key.')
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <form
      id={onboarding ? 'onboarding-api-keys-form' : DESKTOP_API_KEYS_FORM_ID}
      onSubmit={handleSubmit}
    >
      <section
        aria-label="Provider credentials"
        className={cn('flex flex-col', onboarding ? 'gap-3.5' : 'gap-5')}
      >
        {fields.map((field) => {
          const isSet = status[field.name] === true
          const draftValue = drafts[field.name] ?? ''
          const showSavedIcon = isSet && !draftValue
          return (
            <div key={field.name} className="grid gap-2">
              <label
                className={cn(
                  'font-normal text-foreground',
                  onboarding ? 'onboarding-label' : 'text-sm'
                )}
                htmlFor={`desktop-key-${field.name}`}
              >
                {field.label}
              </label>
              <div className="relative min-w-0 flex-1">
                {onboarding ? (
                  <img
                    src={PROVIDER_LOGOS[field.name]}
                    alt=""
                    aria-hidden="true"
                    width={16}
                    height={16}
                    className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 object-contain opacity-40 grayscale"
                  />
                ) : null}
                <Input
                  id={`desktop-key-${field.name}`}
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={Boolean(fieldErrors[field.name])}
                  aria-describedby={
                    fieldErrors[field.name] ? `desktop-key-error-${field.name}` : undefined
                  }
                  value={draftValue}
                  aria-busy={Boolean(verifying[field.name])}
                  onBlur={(event) => {
                    // Buttons own submit/back intent; do not race their click.
                    if (!onboarding || submitting.current || event.relatedTarget?.closest('button'))
                      return
                    const value = event.currentTarget.value.trim()
                    if (value) void verifyAndSave(field.name, value)
                  }}
                  onChange={(event) => {
                    setDrafts((current) => ({
                      ...current,
                      [field.name]: event.target.value,
                    }))
                    setFieldErrors((current) => ({ ...current, [field.name]: '' }))
                  }}
                  className={cn(
                    'pr-10',
                    onboarding &&
                      'h-8 rounded-lg pl-9 text-[13px] transition-[border-color,box-shadow] focus-visible:border-subtle focus-visible:ring-2 focus-visible:ring-border focus-visible:ring-offset-0'
                  )}
                  placeholder={isSet ? '••••••••' : 'Paste key'}
                  disabled={isSaving || Boolean(verifying[field.name])}
                />
                {verifying[field.name] ? (
                  <span className="pointer-events-none absolute right-3 top-1/2 flex -translate-y-1/2 text-subtle">
                    <span
                      role="status"
                      aria-label="Verifying key"
                      className="size-3 shrink-0 animate-spin rounded-full border-[1.5px] border-border-strong border-t-secondary-text motion-reduce:animate-none"
                    />
                  </span>
                ) : fieldErrors[field.name] ? (
                  <span
                    role="img"
                    aria-label="Key verification failed"
                    className="pointer-events-none absolute right-3 top-1/2 flex -translate-y-1/2 text-red-ink"
                  >
                    <HugeiconsIcon
                      icon={CancelCircleIcon}
                      size={17}
                      strokeWidth={1.9}
                      className="[&>path:first-child]:fill-current [&>path:last-child]:stroke-white"
                      aria-hidden
                    />
                  </span>
                ) : showSavedIcon ? (
                  <span
                    aria-label={verifiedKeys[field.name] ? 'Verified and saved' : 'Saved'}
                    className="pointer-events-none absolute right-3 top-1/2 flex -translate-y-1/2 text-muted-foreground"
                  >
                    <HugeiconsIcon icon={Tick02Icon} size={17} strokeWidth={1.9} aria-hidden />
                  </span>
                ) : null}
              </div>
              {fieldErrors[field.name] ? (
                <motion.p
                  id={`desktop-key-error-${field.name}`}
                  role={onboarding ? undefined : 'alert'}
                  className={
                    onboarding ? 'sr-only' : 'flex items-start gap-1.5 text-xs text-destructive'
                  }
                  initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                  animate={{ opacity: 1, y: 0 }}
                >
                  <HugeiconsIcon
                    icon={InformationCircleIcon}
                    size={14}
                    strokeWidth={1.5}
                    className="mt-px shrink-0"
                    aria-hidden
                  />
                  <span>{fieldErrors[field.name]}</span>
                </motion.p>
              ) : null}
              {isSet && !onboarding ? (
                <button
                  type="button"
                  className={cn(
                    'w-fit text-muted-foreground hover:text-foreground',
                    onboarding ? 'onboarding-detail' : 'text-sm'
                  )}
                  disabled={isSaving}
                  onClick={() => void handleClear(field.name)}
                >
                  Remove saved key
                </button>
              ) : null}
            </div>
          )
        })}

        {message ? <p className="text-sm text-strong">{message}</p> : null}
        {error || statusQuery.isError ? (
          <p
            role="alert"
            className={cn('text-red-ink', onboarding ? 'onboarding-detail' : 'text-sm')}
          >
            {error || 'Unable to load provider credential status.'}
          </p>
        ) : null}
      </section>
      {onboarding ? (
        <div className="mt-6 flex items-center justify-between gap-2">
          {onBack ? (
            <Button
              type="button"
              variant="ghost"
              className="-ml-2"
              disabled={isSaving || isVerifying}
              onClick={() => void onBack()}
            >
              <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
              Back
            </Button>
          ) : (
            <span />
          )}
          <motion.div className="ml-auto flex" animate={submitShake}>
            <Button type="submit" disabled={isSaving} aria-busy={isSaving || isVerifying}>
              Continue
            </Button>
          </motion.div>
        </div>
      ) : null}
    </form>
  )
}
