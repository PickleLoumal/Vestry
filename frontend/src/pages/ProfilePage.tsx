import { DesktopApiKeysCard, isDesktopApp } from '@/components/desktop/DesktopApiKeysCard'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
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
import { useQueryClient } from '@tanstack/react-query'
import gsap from 'gsap'
import { Check } from 'lucide-react'
import { type ChangeEvent, type FormEvent, useEffect, useMemo, useRef, useState } from 'react'

const ISO_CURRENCY_CODES = currencyCodes as string[]
const POPULAR_CURRENCIES = ['HKD', 'USD', 'EUR', 'GBP', 'JPY', 'CNY', 'SGD', 'AUD']

gsap.registerPlugin(useGSAP)

const CURRENCY_FLAG_REGIONS = new Map([
  ['ANG', 'cw'],
  ['BOV', 'bo'],
  ['CHE', 'ch'],
  ['CHF', 'ch'],
  ['CHW', 'ch'],
  ['CLF', 'cl'],
  ['CNH', 'cn'],
  ['CNY', 'cn'],
  ['COU', 'co'],
  ['EUR', 'eu'],
  ['GBP', 'gb'],
  ['HKD', 'hk'],
  ['JPY', 'jp'],
  ['MXV', 'mx'],
  ['SHP', 'sh'],
  ['USD', 'us'],
  ['UYI', 'uy'],
  ['UYW', 'uy'],
  ['VES', 've'],
  ['XCD', 'ag'],
])

const currencyDisplayNames =
  typeof Intl !== 'undefined' && 'DisplayNames' in Intl
    ? new Intl.DisplayNames(['en'], { type: 'currency' })
    : null

function getCurrencyName(code: string): string {
  return currencyDisplayNames?.of(code) ?? code
}

function getCurrencyFlagRegion(code: string): string | null {
  const mapped = CURRENCY_FLAG_REGIONS.get(code)
  if (mapped) {
    return mapped
  }
  if (/^[A-Z]{3}$/.test(code)) {
    return code.slice(0, 2).toLowerCase()
  }
  return null
}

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

function useCurrencyPopoverMotion(rootRef: { current: HTMLDivElement | null }, open: boolean) {
  useGSAP(
    () => {
      if (!open) return
      const root = rootRef.current
      if (!root) return
      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return

      const mm = gsap.matchMedia()

      mm.add(
        { reduceMotion: '(prefers-reduced-motion: reduce)' },
        (context) => {
          if (context.conditions?.reduceMotion) return

          const options = gsap.utils
            .toArray<HTMLElement>('[data-currency-option]', root)
            .slice(0, 18)

          const tween = gsap.from(options, {
            autoAlpha: 0,
            y: 5,
            scale: 0.992,
            duration: 0.22,
            ease: 'power2.out',
            stagger: 0.018,
            clearProps: 'all',
          })

          return () => tween.kill()
        },
        root
      )

      return () => mm.revert()
    },
    { dependencies: [open], revertOnUpdate: true }
  )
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

type CurrencyPickerOption = {
  code: string
  name: string
}

function CurrencyBadge({ code }: { code: string }) {
  const [flagFailed, setFlagFailed] = useState(false)
  const flagRegion = getCurrencyFlagRegion(code)
  const showFlag = flagRegion && !flagFailed

  return (
    <span
      aria-hidden="true"
      data-currency-flag
      className="flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-full bg-zinc-100 text-[10px] font-semibold text-zinc-500 shadow-[inset_0_1px_2px_rgba(255,255,255,0.85),0_1px_4px_rgba(24,24,27,0.08)] ring-1 ring-black/[0.06]"
    >
      {showFlag ? (
        <img
          src={`https://flagcdn.com/w80/${flagRegion}.png`}
          srcSet={`https://flagcdn.com/w80/${flagRegion}.png 1x, https://flagcdn.com/w160/${flagRegion}.png 2x`}
          alt=""
          loading="lazy"
          className="size-full object-cover"
          onError={() => setFlagFailed(true)}
        />
      ) : (
        code.slice(0, 2)
      )}
    </span>
  )
}

function CurrencyOptionRow({ option }: { option: CurrencyPickerOption }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <CurrencyBadge code={option.code} />
      <span className="shrink-0 text-sm font-semibold tracking-[-0.02em] text-zinc-950">
        {option.code}
      </span>
      <span className="truncate text-sm text-zinc-500">{option.name}</span>
    </div>
  )
}

function CurrencyPicker({
  id,
  value,
  options,
  userCurrencyCodes,
  disabled,
  onValueChange,
}: {
  id: string
  value: string
  options: CurrencyPickerOption[]
  userCurrencyCodes: string[]
  disabled?: boolean
  onValueChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const popoverContentRef = useRef<HTMLDivElement>(null)
  const selected = options.find((option) => option.code === value)
  const userCurrencySet = useMemo(() => new Set(userCurrencyCodes), [userCurrencyCodes])
  const userCurrencyOptions = userCurrencyCodes
    .map((code) => options.find((option) => option.code === code))
    .filter((option): option is CurrencyPickerOption => Boolean(option))
  const popularOptions = POPULAR_CURRENCIES.filter((code) => !userCurrencySet.has(code))
    .map((code) => options.find((option) => option.code === code))
    .filter((option): option is CurrencyPickerOption => Boolean(option))
  const hiddenFromAll = new Set([...userCurrencyCodes, ...POPULAR_CURRENCIES])
  const allOptions = options.filter((option) => !hiddenFromAll.has(option.code))
  useCurrencyPopoverMotion(popoverContentRef, open)

  const renderOption = (option: CurrencyPickerOption) => (
    <CommandItem
      key={option.code}
      value={`${option.code} ${option.name}`}
      aria-label={option.code}
      data-currency-option
      className="h-14 rounded-xl px-3 transition-colors data-[selected='true']:bg-zinc-50 data-[selected=true]:bg-zinc-50"
      onSelect={() => {
        onValueChange(option.code)
        setOpen(false)
      }}
    >
      <CurrencyOptionRow option={option} />
      {option.code === value ? (
        <span
          aria-label="Selected"
          className="ml-auto flex size-6 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-zinc-500"
        >
          <Check className="size-3.5" strokeWidth={2.2} aria-hidden="true" />
        </span>
      ) : null}
    </CommandItem>
  )

  const renderGroup = (heading: string, groupOptions: CurrencyPickerOption[], className = '') =>
    groupOptions.length > 0 ? (
      <CommandGroup
        heading={heading}
        className={`[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-2 [&_[cmdk-group-heading]]:pt-1 [&_[cmdk-group-heading]]:text-[13px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-zinc-500 ${className}`}
      >
        {groupOptions.map(renderOption)}
      </CommandGroup>
    ) : null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="ghost"
          // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          data-currency-picker
          className="h-16 w-full justify-between rounded-[18px] border border-zinc-100 bg-white px-4 text-left shadow-[0_18px_45px_-34px_rgba(24,24,27,0.45)] transition hover:bg-zinc-50/70 disabled:opacity-50"
        >
          <span className="flex min-w-0 items-center gap-3 rounded-[16px] bg-zinc-50 px-3 py-2 ring-1 ring-black/[0.02]">
            <CurrencyBadge key={selected?.code ?? value} code={selected?.code ?? value} />
            <span className="truncate text-[16px] font-semibold tracking-[-0.02em] text-zinc-950">
              {selected ? selected.code : 'Select Currency'}
            </span>
          </span>
          <span className="ml-4 shrink-0 text-[28px] font-light leading-none tracking-[-0.08em] text-zinc-300">
            0,00{selected ? ` ${selected.code}` : ''}
          </span>
        </Button>
      </PopoverTrigger>
      <PopoverContent
        ref={popoverContentRef}
        align="start"
        sideOffset={12}
        className="w-[min(34rem,var(--radix-popover-trigger-width))] rounded-[18px] border border-zinc-100 bg-white/98 p-4 shadow-[0_24px_70px_-38px_rgba(24,24,27,0.5)] backdrop-blur"
      >
        <Command
          className="[&_[cmdk-input-wrapper]]:border-b-0"
          filter={(value, search) => (value.toLowerCase().includes(search.toLowerCase()) ? 1 : 0)}
        >
          <CommandInput
            placeholder="Type a currency / country"
            className="h-12 text-[15px] placeholder:text-zinc-400"
          />
          <CommandList className="max-h-[26rem] pt-3">
            <CommandEmpty>No matching ISO currency.</CommandEmpty>
            {renderGroup('Your currency', userCurrencyOptions)}
            {renderGroup('Popular currencies', popularOptions, 'mt-3')}
            {renderGroup('All currencies', allOptions, 'mt-3')}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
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
  const [reportingCurrency, setReportingCurrency] = useState('HKD')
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
  const currencyOptions = useMemo<CurrencyPickerOption[]>(
    () =>
      ISO_CURRENCY_CODES.map((code) => ({
        code,
        name: getCurrencyName(code),
      })),
    []
  )
  const userCurrencyCodes = useMemo(
    () => getAccountCurrencyCodes(accounts, canonicalLedger?.reporting_currency),
    [accounts, canonicalLedger?.reporting_currency]
  )

  return (
    <div
      ref={profileRootRef}
      className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-zinc-50/40 px-6 py-6"
    >
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
        <div data-profile-header>
          <p className="text-xs font-medium text-zinc-500">Account</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-[-0.03em] text-zinc-950">Profile</h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-600">
            Manage the identity Vestry shows for your signed-in user. These fields are scoped to
            your account and do not change ledger ownership.
          </p>
        </div>

        <Card data-profile-card className="rounded-[18px] border-zinc-200 bg-white shadow-none">
          <CardHeader>
            <CardTitle className="text-base tracking-[-0.02em]">Reporting currency</CardTitle>
            <CardDescription>
              Reporting currency controls aggregate balances, Quant metrics, and summaries. Accounts
              and transactions keep their original currencies.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="flex flex-col gap-5" onSubmit={handleFinancialPreferencesSubmit}>
              <div className="grid gap-2">
                <CurrencyPicker
                  id="profile-reporting-currency"
                  options={currencyOptions}
                  value={reportingCurrency}
                  userCurrencyCodes={userCurrencyCodes}
                  onValueChange={(value) => setReportingCurrency(normalizeCurrencyCode(value))}
                  disabled={!canonicalLedger}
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

              {financialMessage ? (
                <p className="text-sm text-zinc-700">{financialMessage}</p>
              ) : null}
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

        <Card data-profile-card className="rounded-[18px] border-zinc-200 bg-white shadow-none">
          <CardHeader>
            <CardTitle className="text-base tracking-[-0.02em]">Personal details</CardTitle>
            <CardDescription>
              Upload saves your photo immediately. Username and display name save when you click
              Save profile.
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
                  Optional external image URL (must be reachable by your browser). Empty clears the
                  avatar only after you save profile.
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

        {isDesktopApp() ? <DesktopApiKeysCard /> : null}
      </div>
    </div>
  )
}
