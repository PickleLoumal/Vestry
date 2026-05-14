import emvChipUrl from '@/assets/cards/emv-chip.png'
import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { Card, CardContent } from '@/components/ui/Card'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { ChevronRight } from 'lucide-react'
import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

const ACCOUNT_TYPE_CONFIG = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
  { value: 'income', label: 'Income' },
  { value: 'expense', label: 'Expenses' },
] as const

type AccountTypeKey = (typeof ACCOUNT_TYPE_CONFIG)[number]['value']

function formatMoney(amount: number, currencyCode: string): string {
  return formatCurrency(amount, currencyCode, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

function accountReportingBalance(account: AccountResponse): number {
  return typeof account.current_balance_reporting === 'number' &&
    Number.isFinite(account.current_balance_reporting)
    ? account.current_balance_reporting
    : account.current_balance
}

function ContactlessPaymentMark({ className }: { className?: string }) {
  const stroke = 1.6
  const cx = 0.75
  const cy = 12
  const halfDeg = 36
  const phi = (halfDeg * Math.PI) / 180
  const cos = Math.cos(phi)
  const sin = Math.sin(phi)
  const radii = [7.1, 11.3, 15.6]

  return (
    <svg
      className={className}
      viewBox="0 0 28 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden
    >
      <title>Contactless payment mark</title>
      {radii.map((r) => {
        const x = cx + r * cos
        const yTop = cy - r * sin
        const yBot = cy + r * sin
        return (
          <path
            key={r}
            d={`M ${x.toFixed(2)} ${yTop.toFixed(2)} A ${r} ${r} 0 0 1 ${x.toFixed(2)} ${yBot.toFixed(2)}`}
            stroke="currentColor"
            strokeWidth={stroke}
            strokeLinecap="round"
          />
        )
      })}
    </svg>
  )
}

function accountBadgeLabel(account: AccountResponse): string {
  if (account.subtype === 'credit_card') return 'Credit card'
  if (account.subtype) return account.subtype.replaceAll('_', ' ')
  return account.currency_code
}

function DetailStyleAccountCard({
  account,
  index,
  isSelected,
  onSelect,
  reduceMotion,
  hasStackShadow,
  isLifted,
}: {
  account: AccountResponse
  index: number
  isSelected: boolean
  onSelect: () => void
  reduceMotion: boolean
  hasStackShadow: boolean
  isLifted: boolean
}) {
  const network = resolveCardNetwork(account.card_network, account.name)
  const y = index * 25
  const scale = 1 - index * 0.028

  return (
    <motion.button
      layout
      type="button"
      className={cn(
        'absolute inset-x-0 top-0 mx-auto aspect-[1.586] w-[244px] max-w-[calc(100%-24px)] overflow-hidden rounded-2xl border border-white/15 bg-gradient-to-br from-[#77bba6]/58 to-[#5a9a88]/42 p-4 text-left text-white backdrop-blur-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900 focus-visible:ring-offset-2',
        hasStackShadow && 'shadow-[0_8px_16px_rgba(15,23,42,0.1)]',
        isSelected ? 'z-30' : 'z-10 hover:brightness-105'
      )}
      style={{ zIndex: isLifted ? 80 : 30 - index }}
      initial={false}
      animate={{ y, scale }}
      whileHover={reduceMotion || !isSelected ? undefined : { y: y - 2 }}
      whileTap={reduceMotion ? undefined : { scale: scale * 0.985, rotateX: isSelected ? 3 : 0 }}
      transition={{
        type: 'spring',
        stiffness: 420,
        damping: 34,
        mass: 0.8,
      }}
      onClick={onSelect}
      aria-pressed={isSelected}
      aria-label={`Select ${account.name}`}
    >
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 rounded-2xl bg-gradient-to-tr from-white/15 via-white/[0.04] to-transparent"
      />
      <div className="relative z-10 flex h-full flex-col justify-between">
        <div className="flex items-start justify-between gap-3">
          <img
            src={emvChipUrl}
            alt=""
            width={82}
            height={50}
            draggable={false}
            className="h-6 w-auto select-none opacity-95 mix-blend-luminosity"
          />
          <ContactlessPaymentMark className="size-[18px] shrink-0 text-white opacity-90" />
        </div>

        <div className="flex items-end justify-between gap-4">
          <div className="min-w-0">
            <div className="mb-1 truncate text-[11px] opacity-80">{account.name}</div>
            <div className="truncate font-mono text-[11px] opacity-80">
              {accountBadgeLabel(account)}
            </div>
          </div>
          {network === 'visa' ? (
            <img src={visaLogoUrl} alt="" className="h-3.5 w-auto shrink-0 opacity-90" />
          ) : network === 'mastercard' ? (
            <img src={mastercardSymbolUrl} alt="" className="h-7 w-auto shrink-0 opacity-90" />
          ) : (
            <div className="flex shrink-0 -space-x-2" aria-hidden>
              <div className="size-5 rounded-full bg-red-500/80 mix-blend-multiply" />
              <div className="size-5 rounded-full bg-yellow-500/80 mix-blend-multiply" />
            </div>
          )}
        </div>
      </div>
    </motion.button>
  )
}

function AccountStack({
  accounts,
  selected,
  onSelect,
}: {
  accounts: AccountResponse[]
  selected: AccountResponse
  onSelect: (accountId: string) => void
}) {
  const shouldReduceMotion = useReducedMotion()
  const [liftingId, setLiftingId] = useState<string | null>(null)
  const liftTimerRef = useRef<number | null>(null)
  const clearLiftTimerRef = useRef<number | null>(null)

  useEffect(() => {
    return () => {
      if (liftTimerRef.current != null) window.clearTimeout(liftTimerRef.current)
      if (clearLiftTimerRef.current != null) window.clearTimeout(clearLiftTimerRef.current)
    }
  }, [])

  const ordered = useMemo(() => {
    const selectedIndex = accounts.findIndex((account) => account.id === selected.id)
    if (selectedIndex <= 0) return accounts
    return [
      accounts[selectedIndex],
      ...accounts.slice(selectedIndex + 1),
      ...accounts.slice(0, selectedIndex),
    ]
  }, [accounts, selected.id])

  const visibleAccounts = ordered.slice(0, 4)
  const reduceMotion = Boolean(shouldReduceMotion)

  function handleSelect(accountId: string) {
    if (accountId === selected.id) return
    if (reduceMotion) {
      onSelect(accountId)
      return
    }
    if (liftTimerRef.current != null) window.clearTimeout(liftTimerRef.current)
    if (clearLiftTimerRef.current != null) window.clearTimeout(clearLiftTimerRef.current)
    setLiftingId(accountId)
    liftTimerRef.current = window.setTimeout(() => {
      onSelect(accountId)
      clearLiftTimerRef.current = window.setTimeout(() => setLiftingId(null), 360)
    }, 90)
  }

  return (
    <div className="mx-auto h-[238px] w-full max-w-[276px] overflow-hidden px-0 pb-3 pt-2.5">
      <div className="relative mx-auto h-[224px] w-full">
        {visibleAccounts
          .map((account, index) => (
            <DetailStyleAccountCard
              key={account.id}
              account={account}
              index={index}
              isSelected={index === 0}
              onSelect={() => handleSelect(account.id)}
              reduceMotion={reduceMotion}
              hasStackShadow={index === visibleAccounts.length - 1}
              isLifted={liftingId === account.id}
            />
          ))
          .reverse()}
      </div>
    </div>
  )
}

function SelectedBalancePanel({
  account,
  reportingCurrency,
}: {
  account: AccountResponse
  reportingCurrency: string
}) {
  const mainBalance = accountReportingBalance(account)
  const originalCurrency = account.currency_code
  const showOriginalBalance = originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()

  return (
    <div className="border-t border-dashed border-zinc-200 px-5 py-4">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <div className="text-[11px] font-medium text-zinc-400">Available</div>
          <div className="mt-1.5 flex min-w-0 items-baseline gap-2">
            <div className="truncate text-[23px] font-semibold leading-none tracking-tight text-zinc-900 tabular-nums">
              {formatMoney(mainBalance, reportingCurrency)}
            </div>
            {showOriginalBalance ? (
              <div className="shrink-0 text-[11px] tabular-nums text-zinc-400">
                {formatMoney(account.current_balance, originalCurrency)}
              </div>
            ) : null}
          </div>
        </div>

        <Link
          to={`/accounts/${account.id}`}
          className="group inline-flex size-7 shrink-0 items-center justify-center text-zinc-400 transition-colors hover:text-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900 focus-visible:ring-offset-2"
          aria-label={`Open ${account.name}`}
        >
          <ChevronRight
            className="size-4 transition-transform group-hover:translate-x-0.5"
            strokeWidth={1.25}
            aria-hidden
          />
        </Link>
      </div>
    </div>
  )
}

function GroupPanel({
  label,
  group,
  reportingCurrency,
  className,
}: {
  label: string
  group: AccountResponse[]
  reportingCurrency: string
  className?: string
}) {
  const [selectedId, setSelectedId] = useState<string | null>(group[0]?.id ?? null)

  useEffect(() => {
    if (group.length === 0) {
      setSelectedId(null)
      return
    }
    if (!selectedId || !group.some((account) => account.id === selectedId)) {
      setSelectedId(group[0].id)
    }
  }, [group, selectedId])

  const subtotal = useMemo(() => {
    return group.reduce((sum, acc) => sum + accountReportingBalance(acc), 0)
  }, [group])

  const selectedAccount =
    group.find((account) => account.id === selectedId) ?? group[0] ?? null

  return (
    <Card
      className={cn(
        'mx-auto w-full max-w-[288px] min-w-0 overflow-hidden rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none',
        className
      )}
    >
      <div className="flex h-[29px] w-full items-center justify-between gap-3 px-1">
        <div className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
          <span className="min-w-0 truncate font-normal text-zinc-700">{label}</span>
          <span className="shrink-0 tabular-nums text-muted-foreground/70">{group.length}</span>
        </div>
        {group.length > 0 ? (
          <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
            {formatMoney(subtotal, reportingCurrency)}
          </span>
        ) : null}
      </div>
      <CardContent className="mx-auto min-w-0 max-w-[276px] overflow-hidden rounded-xl bg-white p-0 ring-1 ring-black/[0.02]">
        {group.length > 0 && selectedAccount ? (
          <>
            <AccountStack
              accounts={group}
              selected={selectedAccount}
              onSelect={setSelectedId}
            />
            <SelectedBalancePanel
              account={selectedAccount}
              reportingCurrency={reportingCurrency}
            />
          </>
        ) : (
          <div className="m-4 rounded-xl border border-dashed border-zinc-200 p-6 text-sm text-muted-foreground">
            No {label.toLowerCase()} configured.
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export interface AccountsRosterProps {
  accounts: AccountResponse[]
  reportingCurrency: string
}

export function AccountsRoster({ accounts, reportingCurrency }: AccountsRosterProps) {
  const grouped = useMemo(() => {
    const groups: Record<AccountTypeKey, AccountResponse[]> = {
      asset: [],
      liability: [],
      income: [],
      expense: [],
    }
    for (const account of accounts) {
      const key = account.type as AccountTypeKey
      if (groups[key]) groups[key].push(account)
    }
    for (const key of Object.keys(groups) as AccountTypeKey[]) {
      groups[key].sort((a, b) => a.name.localeCompare(b.name))
    }
    return groups
  }, [accounts])

  const mainPanels = ACCOUNT_TYPE_CONFIG.filter(
    ({ value }) => (value === 'asset' || value === 'liability') && grouped[value].length > 0
  )
  const secondaryPanels = ACCOUNT_TYPE_CONFIG.filter(
    ({ value }) => (value === 'income' || value === 'expense') && grouped[value].length > 0
  )

  if (mainPanels.length === 0 && secondaryPanels.length === 0) return null

  return (
    <section
      aria-label="Accounts roster"
      className="flex w-full max-w-[340px] min-w-0 flex-col gap-6 justify-self-center"
    >
      {mainPanels.length > 0 ? (
        <div className="flex min-w-0 flex-col gap-6">
          {mainPanels.map(({ value, label }) => (
            <GroupPanel
              key={value}
              label={label}
              group={grouped[value]}
              reportingCurrency={reportingCurrency}
            />
          ))}
        </div>
      ) : null}

      {secondaryPanels.length > 0 ? (
        <div className="grid-flow-dense grid grid-cols-1 gap-6 lg:grid-cols-2">
          {secondaryPanels.map(({ value, label }) => (
            <GroupPanel
              key={value}
              label={label}
              group={grouped[value]}
              reportingCurrency={reportingCurrency}
            />
          ))}
        </div>
      ) : null}
    </section>
  )
}
