import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { UserApiError } from '@/lib/userClient'
import {
  type AccountResponse,
  type LedgerResponse,
  useListAccountsAccountsGet,
  useListLedgersLedgersGet,
  useUpdateLedgerLedgersLedgerIdPatch,
} from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { useGSAP } from '@gsap/react'
import { PencilEdit02Icon, UserCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import gsap from 'gsap'
import { type ChangeEvent, type FormEvent, useEffect, useMemo, useRef, useState } from 'react'

const ISO_CURRENCY_CODES = currencyCodes as string[]

gsap.registerPlugin(useGSAP)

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

function getAccountCurrencyCodes(
  accounts: AccountResponse[],
  reportingCurrency?: string | null
): string[] {
  const seen = new Set<string>()
  const currencies: string[] = []

  for (const rawCode of [reportingCurrency, ...accounts.map((account) => account.currency_code)]) {
    const code = normalizeCurrencyCode(rawCode ?? '')
    if (!code || !ISO_CURRENCY_CODES.includes(code) || seen.has(code)) {
      continue
    }
    seen.add(code)
    currencies.push(code)
  }

  return currencies
}

function normalizeCurrencyCode(value: string): string {
  return value.trim().toUpperCase()
}

function useProfileMotion(rootRef: { current: HTMLDivElement | null }) {
  useGSAP(() => {
    const root = rootRef.current
    if (!root) return
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return

    const mm = gsap.matchMedia()

    mm.add(
      { reduceMotion: '(prefers-reduced-motion: reduce)' },
      (context) => {
        if (context.conditions?.reduceMotion) return

        const header = root.querySelector<HTMLElement>('[data-profile-header]')
        const cards = gsap.utils.toArray<HTMLElement>('[data-profile-card]', root)
        const picker = root.querySelector<HTMLElement>('[data-currency-picker]')
        const flags = gsap.utils.toArray<HTMLElement>('[data-currency-flag]', root)
        const targets = [header, ...cards].filter((target): target is HTMLElement =>
          Boolean(target)
        )

        const tl = gsap.timeline({ defaults: { ease: 'power2.out' } })

        tl.from(targets, {
          autoAlpha: 0,
          y: 14,
          scale: 0.99,
          duration: 0.46,
          stagger: 0.07,
          clearProps: 'all',
        })

        if (picker) {
          tl.from(
            picker,
            {
              autoAlpha: 0,
              y: 6,
              scale: 0.992,
              duration: 0.32,
              clearProps: 'all',
            },
            '-=0.2'
          )
        }

        if (flags.length > 0) {
          tl.from(
            flags,
            {
              autoAlpha: 0,
              y: 3,
              scale: 0.86,
              duration: 0.28,
              ease: 'back.out(1.45)',
              stagger: 0.035,
              clearProps: 'all',
            },
            '-=0.18'
          )
        }

        return () => tl.kill()
      },
      root
    )

    return () => mm.revert()
  }, [])
}

function AvatarPreview({
  avatarUrl,
  displayName,
  username,
  disabled,
  onEdit,
}: {
  avatarUrl: string
  displayName: string
  username: string
  disabled: boolean
  onEdit: () => void
}) {
  const [failedAvatarUrl, setFailedAvatarUrl] = useState<string | null>(null)
  const avatarPreviewUrl = avatarUrl.trim()
  const avatarLoadFailed = avatarPreviewUrl !== '' && failedAvatarUrl === avatarPreviewUrl
  const avatarInitial = (displayName || username || 'U').trim().slice(0, 1).toUpperCase()
  const label = displayName || username || 'Your profile'

  return (
    <div className="group relative size-32 rounded-full">
      <div className="flex size-32 shrink-0 items-center justify-center overflow-hidden rounded-full border border-zinc-200 bg-zinc-50 text-3xl font-semibold text-zinc-500 transition-[filter] duration-200 group-hover:blur-[2px] group-focus-within:blur-[2px]">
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
      <button
        type="button"
        aria-label={disabled ? 'Uploading profile photo' : 'Change profile photo'}
        disabled={disabled}
        onClick={onEdit}
        className="absolute inset-0 flex items-center justify-center rounded-full bg-zinc-950/0 text-white opacity-0 transition-[background-color,opacity] duration-200 group-hover:bg-zinc-950/15 group-hover:opacity-100 focus-visible:bg-zinc-950/15 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white disabled:cursor-wait"
      >
        <HugeiconsIcon
          icon={PencilEdit02Icon}
          size={24}
          strokeWidth={1.9}
          className="drop-shadow-[0_1px_2px_rgba(0,0,0,0.75)]"
          aria-hidden
        />
      </button>
    </div>
  )
}

export function ProfilePage() {
  const { me, updateProfile, uploadAvatar } = useUserAuth()
  const queryClient = useQueryClient()
  const profileRootRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [avatarUrl, setAvatarUrl] = useState('')
  const [timezone, setTimezone] = useState('Asia/Hong_Kong')
  const [reportingCurrency, setReportingCurrency] = useState('HKD')
  const timezoneOptions = useMemo(() => {
    try {
      if (typeof Intl !== 'undefined' && 'supportedValuesOf' in Intl) {
        return (Intl as typeof Intl & { supportedValuesOf: (key: string) => string[] }).supportedValuesOf(
          'timeZone'
        )
      }
    } catch {
      /* fall through */
    }
    return ['Asia/Hong_Kong', 'UTC', 'America/New_York', 'Europe/London', 'Asia/Tokyo']
  }, [])
  const [saving, setSaving] = useState(false)
  const [savingFinancialPreferences, setSavingFinancialPreferences] = useState(false)
  const [uploadingAvatar, setUploadingAvatar] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [financialMessage, setFinancialMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [financialError, setFinancialError] = useState<string | null>(null)

  useProfileMotion(profileRootRef)

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const { data: accountsRes } = useListAccountsAccountsGet()
  const updateLedger = useUpdateLedgerLedgersLedgerIdPatch()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = useMemo(() => getCanonicalLedger(ledgers), [ledgers])
  const accounts: AccountResponse[] =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

  useEffect(() => {
    setUsername(me?.username ?? '')
    setDisplayName(me?.displayName ?? '')
    setAvatarUrl(me?.avatarUrl ?? '')
    setTimezone(me?.timezone ?? 'Asia/Hong_Kong')
  }, [me?.username, me?.displayName, me?.avatarUrl, me?.timezone])

  useEffect(() => {
    setReportingCurrency(canonicalLedger?.reporting_currency ?? 'HKD')
  }, [canonicalLedger?.reporting_currency])

  async function saveProfileChanges() {
    setSaving(true)
    setMessage(null)
    setError(null)
    try {
      await updateProfile({
        username,
        displayName: displayName || null,
        avatarUrl: avatarUrl || null,
        timezone: timezone.trim() || 'Asia/Hong_Kong',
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

  async function saveFinancialPreferences() {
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
        queryClient.invalidateQueries({ queryKey: ['goals'] }),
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

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await Promise.all([
      ...(profileChanged ? [saveProfileChanges()] : []),
      ...(financialPreferencesChanged ? [saveFinancialPreferences()] : []),
    ])
  }

  const normalizedReportingCurrency = normalizeCurrencyCode(reportingCurrency)
  const reportingCurrencySupported = ISO_CURRENCY_CODES.includes(normalizedReportingCurrency)
  const profileChanged =
    username !== (me?.username ?? '') ||
    displayName !== (me?.displayName ?? '') ||
    avatarUrl !== (me?.avatarUrl ?? '') ||
    timezone !== (me?.timezone ?? 'Asia/Hong_Kong')
  const financialPreferencesChanged = Boolean(
    canonicalLedger && normalizedReportingCurrency !== canonicalLedger.reporting_currency
  )
  const hasUnsavedChanges = profileChanged || financialPreferencesChanged
  const isSavingChanges = saving || savingFinancialPreferences
  const canSaveChanges =
    hasUnsavedChanges &&
    Boolean(username.trim()) &&
    (!financialPreferencesChanged || reportingCurrencySupported)
  const userCurrencyCodes = useMemo(
    () => getAccountCurrencyCodes(accounts, canonicalLedger?.reporting_currency),
    [accounts, canonicalLedger?.reporting_currency]
  )

  return (
    <div ref={profileRootRef} className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Profile', icon: UserCircleIcon }]} />

      <form className="flex min-h-0 flex-1 flex-col" onSubmit={handleSubmit}>
        <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
          <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
            <header className="mb-2">
              <h1 className="text-2xl font-medium tracking-[-0.03em]">Profile</h1>
              <p className="mt-2 text-sm leading-6 text-zinc-500">
                Manage your personal details and financial preferences.
              </p>
            </header>

            <section data-profile-card className="flex flex-col items-center gap-8">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="sr-only"
                aria-label="Choose profile photo"
                onChange={handleAvatarSelected}
              />
              <AvatarPreview
                avatarUrl={avatarUrl}
                displayName={displayName}
                username={username}
                disabled={uploadingAvatar || saving}
                onEdit={() => fileInputRef.current?.click()}
              />

              <div className="w-full divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200">
                <div className="grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <label
                    className="text-sm font-medium text-zinc-900"
                    htmlFor="profile-display-name"
                  >
                    Display name
                  </label>
                  <Input
                    id="profile-display-name"
                    value={displayName}
                    onChange={(event) => setDisplayName(event.target.value)}
                    maxLength={120}
                    placeholder="Optional"
                    className="focus-visible:border-zinc-400 focus-visible:ring-0 focus-visible:ring-offset-0"
                  />
                </div>

                <div className="grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <label className="text-sm font-medium text-zinc-900" htmlFor="profile-username">
                    Username
                  </label>
                  <div className="relative">
                    <span
                      aria-hidden="true"
                      className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-zinc-400"
                    >
                      @
                    </span>
                    <Input
                      id="profile-username"
                      value={username}
                      onChange={(event) => setUsername(event.target.value)}
                      required
                      minLength={1}
                      maxLength={80}
                      className="pl-7 focus-visible:border-zinc-400 focus-visible:ring-0 focus-visible:ring-offset-0"
                    />
                  </div>
                </div>

                <div className="grid gap-3 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <div>
                    <label className="text-sm font-medium text-zinc-900" htmlFor="profile-timezone">
                      Timezone
                    </label>
                    <p className="mt-1 text-sm leading-5 text-zinc-500">
                      Calendar day for transactions, budgets, and statements.
                    </p>
                  </div>
                  <div>
                    <Input
                      id="profile-timezone"
                      list="profile-timezone-options"
                      value={timezone}
                      onChange={(event) => setTimezone(event.target.value)}
                      maxLength={64}
                      placeholder="Asia/Hong_Kong"
                      className="focus-visible:border-zinc-400 focus-visible:ring-0 focus-visible:ring-offset-0"
                    />
                    <datalist id="profile-timezone-options">
                      {timezoneOptions.map((option) => (
                        <option key={option} value={option} />
                      ))}
                    </datalist>
                  </div>
                </div>
              </div>

              {message ? <p className="w-full text-sm text-zinc-700">{message}</p> : null}
              {error ? <p className="w-full text-sm text-red-600">{error}</p> : null}
            </section>

            <Card data-profile-card className="rounded-[18px] border-zinc-200 bg-white shadow-none">
              <div className="flex flex-col gap-4 p-4">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between sm:gap-8">
                  <div className="min-w-0">
                    <SettingsRowTitle>Reporting currency</SettingsRowTitle>
                    <p className="mt-1 text-sm leading-6 text-zinc-500">
                      Used for totals and financial summaries across Vestry.
                    </p>
                  </div>

                  <div className="flex shrink-0 items-center gap-2 self-start sm:self-auto">
                    <CurrencyPicker
                      id="profile-reporting-currency"
                      currencyCodes={ISO_CURRENCY_CODES}
                      value={reportingCurrency}
                      userCurrencyCodes={userCurrencyCodes}
                      variant="settings"
                      onValueChange={(value) => setReportingCurrency(normalizeCurrencyCode(value))}
                      disabled={!canonicalLedger}
                    />
                  </div>
                </div>

                {!canonicalLedger ? (
                  <p className="text-xs leading-5 text-zinc-500">
                    Initialize a ledger before changing financial preferences.
                  </p>
                ) : !reportingCurrencySupported ? (
                  <p className="text-xs leading-5 text-red-600">
                    Enter a supported ISO 4217 currency code.
                  </p>
                ) : null}
                {financialMessage ? (
                  <p className="text-sm text-zinc-700">{financialMessage}</p>
                ) : null}
                {financialError ? <p className="text-sm text-red-600">{financialError}</p> : null}
              </div>
            </Card>
          </div>
        </main>

        <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
          <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
            <Button type="submit" disabled={!canSaveChanges || isSavingChanges || uploadingAvatar}>
              {isSavingChanges ? 'Saving...' : 'Save changes'}
            </Button>
          </div>
        </footer>
      </form>
    </div>
  )
}
