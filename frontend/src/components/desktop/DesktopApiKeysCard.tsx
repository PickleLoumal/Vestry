import { Input } from '@/components/ui/Input'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FormEvent, useCallback, useEffect, useState } from 'react'

/**
 * BYOK key management for the desktop app.
 *
 * Rendered only when the Electron bridge (`window.vestryDesktop`) exists.
 * Keys are stored encrypted in the macOS Keychain by the main process and
 * injected into the local backend as environment variables; they are
 * write-only from this UI (we can only see whether a key is set).
 */

const KEY_FIELDS = [
  {
    name: 'XAI_API_KEY',
    label: 'xAI API key',
  },
  {
    name: 'GEMINI_API_KEY',
    label: 'Google Gemini API key',
  },
  {
    name: 'ZAI_API_KEY',
    label: 'Z.ai API key',
  },
  {
    name: 'VOYAGE_API_KEY',
    label: 'Voyage AI API key',
  },
] as const

export const DESKTOP_API_KEYS_FORM_ID = 'desktop-api-keys-form'

export type DesktopApiKeysSaveState = {
  hasChanges: boolean
  isSaving: boolean
}

export function isDesktopApp(): boolean {
  return typeof window !== 'undefined' && Boolean(window.vestryDesktop)
}

export function DesktopApiKeysCard({
  onSaveStateChange,
}: {
  onSaveStateChange?: (state: DesktopApiKeysSaveState) => void
}) {
  const bridge = typeof window !== 'undefined' ? window.vestryDesktop : undefined
  const [status, setStatus] = useState<Record<string, boolean>>({})
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [restarting, setRestarting] = useState(false)
  const hasChanges = KEY_FIELDS.some((field) => Boolean((drafts[field.name] ?? '').trim()))
  const isSaving = busyKey !== null || restarting

  const refreshStatus = useCallback(async () => {
    if (!bridge) return
    try {
      setStatus(await bridge.getSecretsStatus())
    } catch {
      // Bridge unavailable — leave status empty.
    }
  }, [bridge])

  useEffect(() => {
    void refreshStatus()
  }, [refreshStatus])

  useEffect(() => {
    onSaveStateChange?.({ hasChanges, isSaving })
  }, [hasChanges, isSaving, onSaveStateChange])

  if (!bridge) return null

  async function applyKeyChanges(successMessage: string) {
    if (!bridge) return
    setRestarting(true)
    try {
      await bridge.restartBackend()
      setMessage(successMessage)
    } finally {
      setRestarting(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!bridge) return
    const pendingKeys = KEY_FIELDS.flatMap((field) => {
      const value = (drafts[field.name] ?? '').trim()
      return value ? [{ name: field.name, value }] : []
    })
    if (pendingKeys.length === 0) return
    setBusyKey('all')
    setMessage(null)
    setError(null)
    try {
      let nextStatus = status
      for (const key of pendingKeys) {
        nextStatus = await bridge.setSecret(key.name, key.value)
      }
      setStatus(nextStatus)
      setDrafts((current) => {
        const next = { ...current }
        for (const key of pendingKeys) next[key.name] = ''
        return next
      })
      await applyKeyChanges(
        pendingKeys.length === 1
          ? 'Key saved and local services updated.'
          : 'Keys saved and local services updated.'
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save and apply keys.')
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
                className="text-sm font-medium text-zinc-900"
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
            </div>
          )
        })}

        {message ? <p className="text-sm text-zinc-700">{message}</p> : null}
        {error ? <p className="text-sm text-red-600">{error}</p> : null}
        {restarting ? <p className="text-sm text-zinc-500">Applying key changes...</p> : null}
      </section>
    </form>
  )
}
