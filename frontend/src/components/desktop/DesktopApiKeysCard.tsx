import { Input } from '@/components/ui/Input'
import { userClient } from '@/lib/userClient'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useCallback, useEffect, useState } from 'react'

/** Write-only BYOK management for locally executed AI providers. */

const KEY_FIELDS = [
  {
    name: 'xai',
    label: 'xAI API key',
  },
  {
    name: 'gemini',
    label: 'Google Gemini API key',
  },
  {
    name: 'glm',
    label: 'GLM API key',
  },
  {
    name: 'deepseek',
    label: 'DeepSeek API key',
  },
  {
    name: 'voyage',
    label: 'Voyage API key',
  },
  {
    name: 'qwen',
    label: 'Qwen API key',
  },
] as const

export const DESKTOP_API_KEYS_FORM_ID = 'desktop-api-keys-form'

export type DesktopApiKeysSaveState = {
  hasChanges: boolean
  isSaving: boolean
}

type CredentialStatusResponse = { configured: Record<string, boolean> }

export function DesktopApiKeysCard({
  onSaveStateChange,
}: {
  onSaveStateChange?: (state: DesktopApiKeysSaveState) => void
}) {
  const [status, setStatus] = useState<Record<string, boolean>>({})
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const hasChanges = KEY_FIELDS.some((field) => Boolean((drafts[field.name] ?? '').trim()))
  const isSaving = busyKey !== null

  const refreshStatus = useCallback(async () => {
    try {
      const response = await userClient.get<CredentialStatusResponse>('/provider-credentials')
      setStatus(response.configured)
    } catch {
      setError('Unable to load provider credential status.')
    }
  }, [])

  useEffect(() => {
    void refreshStatus()
  }, [refreshStatus])

  useEffect(() => {
    onSaveStateChange?.({ hasChanges, isSaving })
  }, [hasChanges, isSaving, onSaveStateChange])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const pendingKeys = KEY_FIELDS.flatMap((field) => {
      const value = (drafts[field.name] ?? '').trim()
      return value ? [{ name: field.name, value }] : []
    })
    if (pendingKeys.length === 0) return
    setBusyKey('all')
    setMessage(null)
    setError(null)
    try {
      for (const key of pendingKeys) {
        await userClient.put<CredentialStatusResponse>(`/provider-credentials/${key.name}`, {
          apiKey: key.value,
        })
      }
      setDrafts((current) => {
        const next = { ...current }
        for (const key of pendingKeys) next[key.name] = ''
        return next
      })
      await refreshStatus()
      setMessage(
        pendingKeys.length === 1 ? 'Key saved for your account.' : 'Keys saved for your account.'
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save and apply keys.')
    } finally {
      setBusyKey(null)
    }
  }

  async function handleClear(provider: string) {
    setBusyKey(provider)
    setMessage(null)
    setError(null)
    try {
      await userClient.delete(`/provider-credentials/${provider}`)
      await refreshStatus()
      setMessage('Key removed from your account.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove key.')
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <form id={DESKTOP_API_KEYS_FORM_ID} onSubmit={handleSubmit}>
      <section aria-label="Provider credentials" className="flex flex-col gap-5">
        {KEY_FIELDS.map((field) => {
          const isSet = status[field.name] === true
          const draftValue = drafts[field.name] ?? ''
          const showSavedIcon = isSet && !draftValue
          return (
            <div key={field.name} className="grid gap-2">
              <label
                className="text-sm font-normal text-zinc-900"
                htmlFor={`desktop-key-${field.name}`}
              >
                {field.label}
              </label>
              <div className="relative min-w-0 flex-1">
                <Input
                  id={`desktop-key-${field.name}`}
                  type="password"
                  autoComplete="off"
                  value={draftValue}
                  onChange={(event) =>
                    setDrafts((current) => ({
                      ...current,
                      [field.name]: event.target.value,
                    }))
                  }
                  className="pr-10"
                  placeholder={isSet ? '••••••••' : 'Paste key'}
                  disabled={isSaving}
                />
                {showSavedIcon ? (
                  <span
                    aria-label="Saved"
                    className="pointer-events-none absolute right-3 top-1/2 flex -translate-y-1/2 text-zinc-500"
                  >
                    <HugeiconsIcon icon={Tick02Icon} size={17} strokeWidth={1.9} aria-hidden />
                  </span>
                ) : null}
              </div>
              {isSet ? (
                <button
                  type="button"
                  className="w-fit text-sm text-zinc-500 hover:text-zinc-900"
                  disabled={isSaving}
                  onClick={() => void handleClear(field.name)}
                >
                  Remove saved key
                </button>
              ) : null}
            </div>
          )
        })}

        {message ? <p className="text-sm text-zinc-700">{message}</p> : null}
        {error ? <p className="text-sm text-red-600">{error}</p> : null}
      </section>
    </form>
  )
}
