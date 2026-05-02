import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { cn, formatCurrency } from '@/lib/utils'
import type { AccountResponse } from '@/shared/api'
import { PlusIcon } from '@radix-ui/react-icons'
import { Eye, EyeOff } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

function maskDigits(name: string): string {
  const digits = name.replace(/\D/g, '')
  const last4 = digits.slice(-4)
  if (last4.length >= 4) return `•••• •••• ${last4}`
  return '•••• •••• ••••'
}

function StackedCardFace({
  account,
  className,
  variant,
}: {
  account: AccountResponse
  className?: string
  variant: 'blue' | 'amber'
}) {
  const network = resolveCardNetwork(account.card_network, account.name)
  const bg =
    variant === 'blue'
      ? 'bg-gradient-to-br from-zinc-800 to-zinc-950'
      : 'bg-gradient-to-br from-zinc-500 to-zinc-700'

  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-xl px-4 py-3 text-white shadow-[0_1px_2px_rgba(0,0,0,0.12),0_14px_30px_rgba(0,0,0,0.14)] ring-1 ring-white/10',
        bg,
        className
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="shrink-0 pt-0.5">
          {network === 'visa' ? (
            <img src={visaLogoUrl} alt="" className="h-5 w-auto opacity-95" draggable={false} />
          ) : network === 'mastercard' ? (
            <img
              src={mastercardSymbolUrl}
              alt=""
              className="h-6 w-auto opacity-95"
              draggable={false}
            />
          ) : (
            <span className="text-xs font-medium tracking-wide">Card</span>
          )}
        </div>
        <div className="min-w-0 text-right text-xs tabular-nums">
          <div>{maskDigits(account.name)}</div>
          <div className="text-[10px] text-white/80">—</div>
        </div>
      </div>
    </div>
  )
}

export interface OverviewWalletCardProps {
  accounts: AccountResponse[]
  /** Prefer liquid assets from overview when available */
  walletBalance: number | null
  currencyBase: string
  isLoading: boolean
}

export function OverviewWalletCard({
  accounts,
  walletBalance,
  currencyBase,
  isLoading,
}: OverviewWalletCardProps) {
  const [hidden, setHidden] = useState(false)

  const liquidFromAccounts = useMemo(() => {
    const liquid = accounts.filter(
      (a) =>
        a.type === 'asset' &&
        (a.subtype === 'checking' || a.subtype === 'savings' || a.subtype === 'cash')
    )
    return liquid.reduce((s, a) => s + a.current_balance, 0)
  }, [accounts])

  const displayBalance = walletBalance ?? liquidFromAccounts

  const creditStack = useMemo(
    () => accounts.filter((a) => a.type === 'liability' && a.subtype === 'credit_card').slice(0, 2),
    [accounts]
  )

  return (
    <Card className="border-none shadow-none">
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0 px-0 pb-4 pt-0">
        <CardTitle className="text-lg font-medium tracking-tight">Cards</CardTitle>
        <Button
          size="sm"
          variant="default"
          className="h-10 shrink-0 gap-1.5 rounded-lg bg-zinc-900 px-3 text-xs font-medium text-white hover:bg-zinc-800"
          asChild
        >
          <Link to="/accounts">
            <PlusIcon className="size-4" aria-hidden />
            Add Card
          </Link>
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 px-0 pb-0">
        <div className="flex flex-col gap-4 rounded-[28px] border border-zinc-200/70 p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)]">
          {isLoading ? (
            <Skeleton className="h-36 w-full rounded-xl" />
          ) : creditStack.length === 0 ? (
            <div className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground [text-wrap:pretty]">
              No credit cards on file. Add an account to see cards here.
            </div>
          ) : (
            <div className="relative flex flex-col gap-0">
              {creditStack[0] ? (
                <StackedCardFace account={creditStack[0]} variant="blue" className="z-20 w-full" />
              ) : null}
              {creditStack[1] ? (
                <StackedCardFace
                  account={creditStack[1]}
                  variant="amber"
                  className="z-10 -mt-12 w-full"
                />
              ) : null}
            </div>
          )}

          <div className="flex flex-col gap-1 pt-2">
            <span className="text-sm font-medium text-muted-foreground">Wallet Balance</span>
            <div className="flex items-center gap-2">
              <p className="text-3xl font-semibold tabular-nums tracking-tight text-foreground">
                {isLoading ? '—' : hidden ? '••••••' : formatCurrency(displayBalance, currencyBase)}
              </p>
              <button
                type="button"
                onClick={() => setHidden((h) => !h)}
                className="inline-flex size-10 items-center justify-center rounded-lg text-muted-foreground transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-foreground active:scale-[0.96]"
                aria-label={hidden ? 'Show balance' : 'Hide balance'}
              >
                {hidden ? (
                  <EyeOff className="size-4" aria-hidden />
                ) : (
                  <Eye className="size-4" aria-hidden />
                )}
              </button>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <Button
            variant="outline"
            size="sm"
            className="h-10 rounded-lg border-zinc-200/80 text-sm font-medium shadow-sm"
            asChild
          >
            <Link to="/transactions">
              <svg
                aria-hidden="true"
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="mr-2 size-4 shrink-0 translate-y-px"
              >
                <rect width="14" height="20" x="5" y="2" rx="2" ry="2" />
                <path d="M12 18h.01" />
                <path d="M16 12h-4" />
                <path d="m14 10 2 2-2 2" />
              </svg>
              Top Up
            </Link>
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="h-10 rounded-lg border-zinc-200/80 text-sm font-medium shadow-sm"
            asChild
          >
            <Link to="/transactions">
              <svg
                aria-hidden="true"
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="mr-2 size-4 shrink-0 translate-y-px"
              >
                <path d="M16 3h5v5" />
                <path d="M8 3H3v5" />
                <path d="M12 22v-8.3a4 4 0 0 0-1.172-2.872L3 3" />
                <path d="m15 9 6-6" />
              </svg>
              Transfer
            </Link>
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="h-10 rounded-lg border-zinc-200/80 text-sm font-medium shadow-sm"
            asChild
          >
            <Link to="/transactions">
              <svg
                aria-hidden="true"
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="mr-2 size-4 shrink-0 translate-y-px"
              >
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" x2="12" y1="15" y2="3" />
              </svg>
              Request
            </Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
