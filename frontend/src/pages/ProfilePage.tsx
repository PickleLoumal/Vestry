import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { TimezoneMapSelectDialog } from '@/components/profile/TimezoneMapSelectDialog'
import { getTimezoneDisplayParts } from '@/components/profile/timezoneDisplay'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { UserApiError } from '@/lib/userClient'
import {
  type AccountResponse,
  useListAccountsAccountsGet,
  useUpdateLedgerLedgersLedgerIdPatch,
} from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { useGSAP } from '@gsap/react'
import { PencilEdit02Icon, UserCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import gsap from 'gsap'
import { type ChangeEvent, type FormEvent, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

const ISO_CURRENCY_CODES = currencyCodes as string[]

gsap.registerPlugin(useGSAP)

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
      <div className="flex size-32 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border bg-surface-soft text-3xl font-semibold text-muted-foreground transition-[filter] duration-200 group-hover:blur-[2px] group-focus-within:blur-[2px]">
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
  const [timezone, setTimezone] = useState('')
  const [timezonePickerOpen, setTimezonePickerOpen] = useState(false)
  const [reportingCurrency, setReportingCurrency] = useState('')
  const [saving, setSaving] = useState(false)
  const [savingFinancialPreferences, setSavingFinancialPreferences] = useState(false)
  const [uploadingAvatar, setUploadingAvatar] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [financialError, setFinancialError] = useState<string | null>(null)

  useProfileMotion(profileRootRef)

  const { currency: savedReportingCurrency, ledger: canonicalLedger } = useReportingCurrency()
  const { data: accountsRes } = useListAccountsAccountsGet()
  const updateLedger = useUpdateLedgerLedgersLedgerIdPatch()
  const accounts = accountsRes?.data ?? []

  useEffect(() => {
    setUsername(me?.username ?? '')
    setDisplayName(me?.displayName ?? '')
    setAvatarUrl(me?.avatarUrl ?? '')
    setTimezone(me?.timezone ?? '')
  }, [me?.username, me?.displayName, me?.avatarUrl, me?.timezone])

  useEffect(() => {
    if (savedReportingCurrency) setReportingCurrency(savedReportingCurrency)
  }, [savedReportingCurrency])

  async function saveProfileChanges() {
    setSaving(true)
    setError(null)
    try {
      await updateProfile({
        username,
        displayName: displayName || null,
        avatarUrl: avatarUrl || null,
        timezone: timezone.trim(),
      })
      toast.success('Profile updated', { icon: toastIcons.edit })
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
    setError(null)
    setUploadingAvatar(true)
    try {
      const data = await uploadAvatar(file)
      setAvatarUrl(data.avatarUrl ?? '')
      toast.success('Photo uploaded', { icon: toastIcons.upload })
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
    setFinancialError(null)
    try {
      const updated = await updateLedger.mutateAsync({
        ledgerId: canonicalLedger.id,
        data: { reporting_currency: normalized },
      })
      setReportingCurrency(updated.reporting_currency)
      queryClient.setQueriesData<{ items: (typeof canonicalLedger)[] }>(
        { queryKey: ['/ledgers'] },
        (current) =>
          current && {
            ...current,
            items: current.items.map((ledger) => (ledger.id === updated.id ? updated : ledger)),
          }
      )
      // Saving ends at the committed setting. Active reports refresh independently.
      void queryClient.invalidateQueries({ queryKey: ['/ledgers'] })
      void invalidateLedgerDerivedQueries(queryClient, { reset: true })
      toast.success('Financial preferences updated', { icon: toastIcons.save })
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
    timezone !== (me?.timezone ?? '')
  const financialPreferencesChanged = Boolean(
    canonicalLedger && normalizedReportingCurrency !== canonicalLedger.reporting_currency
  )
  const hasUnsavedChanges = profileChanged || financialPreferencesChanged
  const isSavingChanges = saving || savingFinancialPreferences
  const canSaveChanges =
    hasUnsavedChanges &&
    Boolean(username.trim() && timezone.trim()) &&
    (!financialPreferencesChanged || reportingCurrencySupported)
  const userCurrencyCodes = useMemo(
    () => getAccountCurrencyCodes(accounts, canonicalLedger?.reporting_currency),
    [accounts, canonicalLedger?.reporting_currency]
  )
  const timezoneDisplay = getTimezoneDisplayParts(timezone)

  return (
    <div ref={profileRootRef} className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Profile', icon: UserCircleIcon }]} />

      <form className="flex min-h-0 flex-1 flex-col" onSubmit={handleSubmit}>
        <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
          <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
            <header className="mb-2">
              <h1 className="text-2xl font-medium tracking-[-0.03em]">Profile</h1>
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

              <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS} w-full`}>
                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <label
                    className="text-sm font-normal text-foreground"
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
                    className="h-8 w-full rounded-[9px] px-2.5 py-0 text-right text-[13px] focus-visible:border-border focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-0 sm:w-60 sm:max-w-full sm:justify-self-end md:text-[13px]"
                  />
                </div>

                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <label className="text-sm font-normal text-foreground" htmlFor="profile-username">
                    Username
                  </label>
                  <div className="relative w-full sm:w-60 sm:max-w-full sm:justify-self-end">
                    <span
                      aria-hidden="true"
                      className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[13px] text-subtle"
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
                      className="h-8 w-full rounded-[9px] py-0 pl-7 pr-2.5 text-right text-[13px] focus-visible:border-border focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-0 md:text-[13px]"
                    />
                  </div>
                </div>

                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <div>
                    <label className="text-sm font-normal text-foreground" htmlFor="profile-timezone">
                      Timezone
                    </label>
                  </div>
                  <div className="w-full sm:w-60 sm:max-w-full sm:justify-self-end">
                    <button
                      type="button"
                      id="profile-timezone"
                      onClick={() => setTimezonePickerOpen(true)}
                      className="flex h-8 w-full items-center justify-end gap-2 rounded-[9px] border border-border bg-background px-2.5 text-right text-[13px] text-foreground transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                    >
                      <span className="ml-auto flex min-w-0 items-center justify-end gap-2 leading-4">
                        <span className="shrink-0 tabular-nums text-subtle">
                          {timezoneDisplay.offset}
                        </span>
                        <span className="truncate">{timezoneDisplay.location}</span>
                      </span>
                      <HugeiconsIcon
                        icon={ArrowDown01Icon}
                        size={13}
                        strokeWidth={1.7}
                        className="shrink-0 text-subtle"
                        aria-hidden
                      />
                    </button>
                  </div>
                </div>
              </div>

              {error ? <p className="w-full text-sm text-red-ink">{error}</p> : null}
            </section>

            <Card data-profile-card className={`${GROUPED_FORM_SURFACE_CLASS} w-full shadow-none`}>
              <div className="flex flex-col gap-4 px-4 py-3">
                <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(16rem,1fr)] sm:items-center sm:gap-8">
                  <div className="min-w-0">
                    <SettingsRowTitle>Reporting currency</SettingsRowTitle>
                  </div>

                  <div className="flex min-w-0 justify-end">
                    <CurrencyPicker
                      id="profile-reporting-currency"
                      currencyCodes={ISO_CURRENCY_CODES}
                      value={reportingCurrency}
                      userCurrencyCodes={userCurrencyCodes}
                      variant="settings"
                      triggerClassName="h-8 rounded-[9px] supports-[corner-shape:squircle]:rounded-[16.2px] px-2.5"
                      onValueChange={(value) => setReportingCurrency(normalizeCurrencyCode(value))}
                      disabled={!canonicalLedger}
                    />
                  </div>
                </div>

                {!canonicalLedger ? (
                  <p className="text-xs leading-5 text-muted-foreground">
                    Initialize a ledger before changing financial preferences.
                  </p>
                ) : !reportingCurrencySupported ? (
                  <p className="text-xs leading-5 text-red-ink">
                    Enter a supported ISO 4217 currency code.
                  </p>
                ) : null}
                {financialError ? <p className="text-sm text-red-ink">{financialError}</p> : null}
              </div>
            </Card>
          </div>
        </main>

        <footer className="shrink-0 border-t border-border bg-background px-8 py-3 lg:px-16">
          <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
            <Button
              type="submit"
              size="sm"
              disabled={!canSaveChanges || isSavingChanges || uploadingAvatar}
            >
              Save changes
            </Button>
          </div>
        </footer>
      </form>

      <TimezoneMapSelectDialog
        open={timezonePickerOpen}
        value={timezone}
        onOpenChange={setTimezonePickerOpen}
        onValueChange={setTimezone}
      />
    </div>
  )
}
