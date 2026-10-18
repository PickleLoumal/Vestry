import { CalendarCheckIn01Icon, CalendarCheckOut01Icon } from '@hugeicons/core-free-icons'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { VestryDatePicker } from '@/components/ui/VestryDatePicker'
import type { AccountResponse } from '@/shared/api'
import { ApiError } from '@/shared/api/fetcher'
import {
  getListAccountsAccountsGetQueryKey,
  updateCreditCardCurrentCycleAccountsAccountIdCurrentCyclePatch,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import {
  ArrowRight01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { format, isValid, parseISO } from 'date-fns'
import { type ComponentProps, useState } from 'react'

type CycleDates = { closing_date: string; due_date: string }
const dateTriggerClassName =
  '-mx-2 -my-1 inline-flex items-center gap-2 whitespace-nowrap rounded-full px-2 py-1 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted disabled:opacity-50'

export function AccountCycleEditor({ account }: { account: AccountResponse }) {
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const credit = account.credit_card
  const dates: CycleDates = {
    closing_date: credit?.current_statement_date ?? '',
    due_date: credit?.current_payment_due_date ?? '',
  }
  const showYear = dates.closing_date.slice(0, 4) !== dates.due_date.slice(0, 4)

  async function save(field: keyof CycleDates, value: string) {
    if (busy || dates[field] === value) return
    const next = { ...dates, [field]: value }
    if (!next.closing_date || !next.due_date || next.due_date <= next.closing_date) {
      setError('Payment due date must follow the statement date.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await updateCreditCardCurrentCycleAccountsAccountIdCurrentCyclePatch(account.id, {
        ...next,
        expected_closing_date: dates.closing_date,
        expected_due_date: dates.due_date,
      })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() }),
        queryClient.invalidateQueries({ queryKey: ['accounts', account.id, 'statements'] }),
        invalidateLedgerDerivedQueries(queryClient),
      ])
    } catch (cause) {
      const detail = cause instanceof ApiError ? (cause.body as { detail?: unknown })?.detail : null
      setError(typeof detail === 'string' ? detail : 'Could not save cycle dates. Try again.')
      if (cause instanceof ApiError && cause.status === 409) {
        await queryClient.invalidateQueries({ queryKey: getListAccountsAccountsGetQueryKey() })
      }
    } finally {
      setBusy(false)
    }
  }

  function datePicker(
    field: keyof CycleDates,
    label: string,
    icon: ComponentProps<typeof NavigationIcon>['icon']
  ) {
    const value = dates[field]
    const date = value ? parseISO(value) : null
    return (
      <VestryDatePicker
        value={value}
        ariaLabel={label}
        disabled={busy}
        onChange={(next) => {
          void save(field, next)
        }}
        triggerClassName={dateTriggerClassName}
        trigger={
          <>
            <NavigationIcon
              icon={icon}
              classicIcon={field === 'closing_date' ? CalendarCheckIn01Icon : CalendarCheckOut01Icon}
              size={16}
              strokeWidth={1.7}
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
            {date && isValid(date) ? (
              <time dateTime={value} title={value}>
                {format(date, showYear ? 'MMM do, yyyy' : 'MMM do')}
              </time>
            ) : (
              '—'
            )}
          </>
        }
      />
    )
  }

  return (
    <div className="min-w-0 space-y-3" aria-busy={busy}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        {datePicker('closing_date', 'Edit statement date', 'ui_calendar_move_left')}
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="shrink-0 text-muted-foreground"
          aria-hidden
        />
        {datePicker('due_date', 'Edit payment due date', 'ui_calendar_move')}
      </div>
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
