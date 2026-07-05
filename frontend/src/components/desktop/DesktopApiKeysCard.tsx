import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useCallback, useEffect, useState } from 'react'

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
    hint: 'Powers agent chat, live search, and the reasoning pipeline.',
  },
  {
    name: 'GEMINI_API_KEY',
    label: 'Google Gemini API key',
    hint: 'Optional alternative LLM provider.',
  },
  {
    name: 'ZAI_API_KEY',
    label: 'Z.ai API key',
    hint: 'Enables the GLM 5.2 chat provider.',
  },
  {
    name: 'VOYAGE_API_KEY',
    label: 'Voyage AI API key',
    hint: 'Optional; enables semantic memory and RAG embeddings.',
  },
] as const

export function isDesktopApp(): boolean {
  return typeof window !== 'undefined' && Boolean(window.vestryDesktop)
}

export function DesktopApiKeysCard() {
  const bridge = typeof window !== 'undefined' ? window.vestryDesktop : undefined
  const [status, setStatus] = useState<Record<string, boolean>>({})
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [restarting, setRestarting] = useState(false)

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

  async function handleSave(name: string) {
    if (!bridge) return
    const value = (drafts[name] ?? '').trim()
    if (!value) return
    setBusyKey(name)
    setMessage(null)
    setError(null)
    try {
      setStatus(await bridge.setSecret(name, value))
      setDrafts((current) => ({ ...current, [name]: '' }))
      await applyKeyChanges('Key saved and local services updated.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save and apply key.')
    } finally {
      setBusyKey(null)
    }
  }

  async function handleClear(name: string) {
    if (!bridge) return
    setBusyKey(name)
    setMessage(null)
    setError(null)
    try {
      setStatus(await bridge.clearSecret(name))
      await applyKeyChanges('Key removed and local services updated.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove and apply key.')
    } finally {
      setBusyKey(null)
    }
  }

  return (
    <Card data-profile-card className="rounded-[18px] border-zinc-200 bg-white shadow-none">
      <CardHeader>
        <CardTitle className="text-base tracking-[-0.02em]">AI provider keys</CardTitle>
        <CardDescription>
          Bring your own keys. They are encrypted into the macOS Keychain and used only by the local
          Vestry services on this Mac — your ledger data never leaves the machine.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-5">
          {KEY_FIELDS.map((field) => {
            const isSet = status[field.name] === true
            return (
              <div key={field.name} className="grid gap-2">
                <div className="flex items-center justify-between">
                  <label
                    className="text-sm font-medium text-zinc-900"
                    htmlFor={`desktop-key-${field.name}`}
                  >
                    {field.label}
                  </label>
                  <span
                    className={`text-xs font-medium ${isSet ? 'text-zinc-700' : 'text-zinc-400'}`}
                  >
                    {isSet ? 'Configured' : 'Not set'}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <Input
                    id={`desktop-key-${field.name}`}
                    type="password"
                    autoComplete="off"
                    value={drafts[field.name] ?? ''}
                    onChange={(event) =>
                      setDrafts((current) => ({
                        ...current,
                        [field.name]: event.target.value,
                      }))
                    }
                    placeholder={isSet ? '••••••••  (saved)' : 'Paste key'}
                  />
                  <Button
                    type="button"
                    size="sm"
                    disabled={busyKey !== null || restarting || !(drafts[field.name] ?? '').trim()}
                    onClick={() => void handleSave(field.name)}
                  >
                    {busyKey === field.name ? 'Applying...' : 'Save'}
                  </Button>
                  {isSet ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={busyKey !== null || restarting}
                      onClick={() => void handleClear(field.name)}
                    >
                      {busyKey === field.name ? 'Applying...' : 'Remove'}
                    </Button>
                  ) : null}
                </div>
                <p className="text-xs leading-5 text-zinc-500">{field.hint}</p>
              </div>
            )
          })}

          {message ? <p className="text-sm text-zinc-700">{message}</p> : null}
          {error ? <p className="text-sm text-red-600">{error}</p> : null}
          {restarting ? <p className="text-sm text-zinc-500">Applying key changes...</p> : null}
        </div>
      </CardContent>
    </Card>
  )
}
