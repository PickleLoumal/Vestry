import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Combobox, type ComboboxOption } from '@/components/ui/Combobox'
import { Input } from '@/components/ui/Input'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { UserApiError } from '@/lib/userClient'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  useListLedgersLedgersGet,
  useUpdateLedgerLedgersLedgerIdPatch,
  type LedgerResponse,
} from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { useQueryClient } from '@tanstack/react-query'
import { type ChangeEvent, type FormEvent, useEffect, useMemo, useRef, useState } from 'react'

const ISO_CURRENCY_CODES = currencyCodes as string[]

function getLedgerCreatedAtMs(createdAt: string | null | undefined): number {
  const timestamp = Date.parse(createdAt ?? '')
  return Number.isNaN(timestamp) ? Number.POSITIVE_INFINITY : timestamp
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function normalizeCurrencyCode(value: string): string {
  return value.trim().toUpperCase()
}

function AvatarPreview({
  avatarUrl,
  displayName,
  username,
}: {
  avatarUrl: string
  displayName: string
  username: string
}) {
  const [failedAvatarUrl, setFailedAvatarUrl] = useState<string | null>(null)
  const avatarPreviewUrl = avatarUrl.trim()
  const avatarLoadFailed = avatarPreviewUrl !== '' && failedAvatarUrl === avatarPreviewUrl
  const avatarInitial = (displayName || username || 'U').trim().slice(0, 1).toUpperCase()
  const label = displayName || username || 'Your profile'

  return (
    <div className="flex items-center gap-4 rounded-lg border border-zinc-200 bg-zinc-50/70 p-4">
      <div className="flex size-16 shrink-0 items-center justify-center overflow-hidden rounded-full border border-zinc-200 bg-white text-lg font-semibold text-zinc-600">
        {avatarPreviewUrl && !avatarLoadFailed ? (
          <img
            src={avatarPreviewUrl}
            alt={label === 'Your profile' ? 'Profile avatar' : `${label} avatar`}
            className="size-full object-cover"
            onError={() => setFailedAvatarUrl(avatarPreviewUrl)}
          />
        ) : (
          <span aria-hidden>{avatarInitial}</span>
        )}
      </div>
      <div className="min-w-0">
        <p className="text-sm font-medium text-zinc-900">{label}</p>
        <p className="mt-1 text-xs leading-5 text-zinc-500">
          {avatarPreviewUrl
            ? avatarLoadFailed
              ? 'Avatar image could not be loaded. Check the URL is public.'
              : 'Preview updates when you upload a photo or paste a URL.'
            : 'Upload a photo or add an avatar URL.'}
        </p>
      </div>
    </div>
  )
}

export function ProfilePage() {
  const { me, updateProfile, uploadAvatar } = useUserAuth()
  const queryClient = useQueryClient()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [avatarUrl, setAvatarUrl] = useState('')
  const [reportingCurrency, setReportingCurrency] = useState('HKD')
  const [saving, setSaving] = useState(false)
  const [savingFinancialPreferences, setSavingFinancialPreferences] = useState(false)
  const [uploadingAvatar, setUploadingAvatar] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [financialMessage, setFinancialMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [financialError, setFinancialError] = useState<string | null>(null)

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const updateLedger = useUpdateLedgerLedgersLedgerIdPatch()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = useMemo(() => getCanonicalLedger(ledgers), [ledgers])

  useEffect(() => {
    setUsername(me?.username ?? '')
    setDisplayName(me?.displayName ?? '')
    setAvatarUrl(me?.avatarUrl ?? '')
  }, [me?.username, me?.displayName, me?.avatarUrl])

  useEffect(() => {
    setReportingCurrency(canonicalLedger?.reporting_currency ?? 'HKD')
  }, [canonicalLedger?.reporting_currency])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setMessage(null)
    setError(null)
    try {
      await updateProfile({
        username,
        displayName: displayName || null,
        avatarUrl: avatarUrl || null,
      })
      setMessage('Profile updated.')
    } catch (err) {
      const detail =
        err instanceof UserApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Failed to update profile.'
      setError(detail)
    } finally {
      setSaving(false)
    }
  }

  async function handleAvatarSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setMessage(null)
    setError(null)
    setUploadingAvatar(true)
    try {
      const data = await uploadAvatar(file)
      setAvatarUrl(data.avatarUrl ?? '')
      setMessage('Photo uploaded.')
    } catch (err) {
      const detail =
        err instanceof UserApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Upload failed.'
      setError(detail)
    } finally {
      setUploadingAvatar(false)
    }
  }

  async function handleFinancialPreferencesSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canonicalLedger) return
    const normalized = normalizeCurrencyCode(reportingCurrency)
    setSavingFinancialPreferences(true)
    setFinancialMessage(null)
    setFinancialError(null)
    try {
      await updateLedger.mutateAsync({
        ledgerId: canonicalLedger.id,
        data: { reporting_currency: normalized },
      })
      setReportingCurrency(normalized)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['/ledgers'] }),
        invalidateLedgerDerivedQueries(queryClient),
        queryClient.invalidateQueries({ queryKey: ['piggy-banks'] }),
      ])
      setFinancialMessage('Financial preferences updated.')
    } catch (err) {
      const detail =
        err instanceof Error && err.message.trim()
          ? err.message
          : 'Failed to update financial preferences.'
      setFinancialError(detail)
    } finally {
      setSavingFinancialPreferences(false)
    }
  }

  const normalizedReportingCurrency = normalizeCurrencyCode(reportingCurrency)
  const reportingCurrencySupported = ISO_CURRENCY_CODES.includes(normalizedReportingCurrency)
  const currencyOptions = useMemo<ComboboxOption[]>(
    () =>
      ISO_CURRENCY_CODES.map((code) => ({
        value: code,
        label: code,
      })),
    []
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-zinc-50/40 px-6 py-6">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
        <div>
          <p className="text-xs font-medium text-zinc-500">Account</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-[-0.03em] text-zinc-950">
            Profile
          </h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-600">
            Manage the identity Vestry shows for your signed-in user. These fields are scoped to
            your account and do not change ledger ownership.
          </p>
        </div>

        <Card className="border-zinc-200 bg-white shadow-none">
          <CardHeader>
            <CardTitle className="text-base tracking-[-0.02em]">Personal details</CardTitle>
            <CardDescription>
              Upload saves your photo immediately. Username and display name save when you click Save profile.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="flex flex-col gap-5" onSubmit={handleSubmit}>
              <AvatarPreview avatarUrl={avatarUrl} displayName={displayName} username={username} />

              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="sr-only"
                  aria-label="Choose profile photo"
                  onChange={handleAvatarSelected}
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={uploadingAvatar || saving}
                  onClick={() => fileInputRef.current?.click()}
                >
                  {uploadingAvatar ? 'Uploading...' : 'Upload photo'}
                </Button>
                <span className="text-xs text-zinc-500">JPEG / PNG / WebP · max 2MB</span>
              </div>

              <div className="grid gap-2">
                <label className="text-sm font-medium text-zinc-900" htmlFor="profile-username">
                  Username
                </label>
                <Input
                  id="profile-username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  required
                  minLength={1}
                  maxLength={80}
                />
              </div>

              <div className="grid gap-2">
                <label className="text-sm font-medium text-zinc-900" htmlFor="profile-display-name">
                  Display name
                </label>
                <Input
                  id="profile-display-name"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  maxLength={120}
                  placeholder="Optional"
                />
              </div>

              <div className="grid gap-2">
                <label className="text-sm font-medium text-zinc-900" htmlFor="profile-avatar-url">
                  Avatar URL
                </label>
                <Input
                  id="profile-avatar-url"
                  value={avatarUrl}
                  onChange={(event) => setAvatarUrl(event.target.value)}
                  maxLength={1000}
                  placeholder="https://..."
                />
                <p className="text-xs leading-5 text-zinc-500">
                  Optional external image URL (must be reachable by your browser). Empty clears the avatar only after you save profile.
                </p>
              </div>

              {message ? <p className="text-sm text-zinc-700">{message}</p> : null}
              {error ? <p className="text-sm text-red-600">{error}</p> : null}

              <div className="flex items-center justify-end gap-2">
                <Button type="submit" disabled={saving || !username.trim()}>
                  {saving ? 'Saving...' : 'Save profile'}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        <Card className="border-zinc-200 bg-white shadow-none">
          <CardHeader>
            <CardTitle className="text-base tracking-[-0.02em]">Financial preferences</CardTitle>
            <CardDescription>
              Reporting currency controls aggregate balances, Quant metrics, and summaries. Accounts and transactions keep their original currencies.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="flex flex-col gap-5" onSubmit={handleFinancialPreferencesSubmit}>
              <div className="grid gap-2">
                <label className="text-sm font-medium text-zinc-900" htmlFor="profile-reporting-currency">
                  Reporting currency
                </label>
                <Combobox
                  id="profile-reporting-currency"
                  options={currencyOptions}
                  value={reportingCurrency}
                  onValueChange={(value) => setReportingCurrency(normalizeCurrencyCode(value))}
                  placeholder="Select reporting currency"
                  searchPlaceholder="Search ISO currency code..."
                  emptyText="No matching ISO currency."
                  disabled={!canonicalLedger}
                  triggerClassName="h-11 justify-between rounded-md border border-input bg-background px-3 py-2 text-base font-normal hover:bg-background md:text-sm"
                />
                {!canonicalLedger ? (
                  <p className="text-xs leading-5 text-zinc-500">
                    Initialize a ledger before changing financial preferences.
                  </p>
                ) : !reportingCurrencySupported ? (
                  <p className="text-xs leading-5 text-red-600">
                    Enter a supported ISO 4217 currency code.
                  </p>
                ) : null}
              </div>

              {financialMessage ? <p className="text-sm text-zinc-700">{financialMessage}</p> : null}
              {financialError ? <p className="text-sm text-red-600">{financialError}</p> : null}

              <div className="flex items-center justify-end gap-2">
                <Button
                  type="submit"
                  disabled={
                    savingFinancialPreferences ||
                    !canonicalLedger ||
                    !reportingCurrencySupported ||
                    normalizedReportingCurrency === canonicalLedger.reporting_currency
                  }
                >
                  {savingFinancialPreferences ? 'Saving...' : 'Save financial preferences'}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
