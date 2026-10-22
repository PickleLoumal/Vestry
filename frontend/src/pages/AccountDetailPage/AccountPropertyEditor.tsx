import { Coins01Icon, CreditCardIcon, Globe02Icon, Layers01Icon, Wallet01Icon } from '@hugeicons/core-free-icons'
import {
  ACCOUNT_KIND_OPTIONS,
  CARD_NETWORK_OPTIONS,
} from '@/components/accounts/accountClassification'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { metaPillInputClassName } from '@/components/transactions/review-detail'
import { VestryDatePicker } from '@/components/ui/VestryDatePicker'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import type { AccountResponse, AccountUpdateRequest } from '@/shared/api'
import { ApiError } from '@/shared/api/fetcher'
import {
  getGetAccountAccountsAccountIdGetQueryKey,
  getListAccountsAccountsGetQueryKey,
  updateAccountAccountsAccountIdPut,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import currencyCodes from '@/shared/currency-codes.json'
import {
  currencyAmountInputToWire,
  currencyMinorUnits,
  formatCurrencyAmountForWire,
  groupCurrencyAmountInput,
} from '@/shared/currencyMoney'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  type ComponentProps,
  type ReactNode,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'

export type EditableAccountProperty =
  | 'name'
  | 'account_type'
  | 'currency_code'
  | 'card_network'
  | 'credit_limit'
const triggerClassName =
  '-mx-2 -my-1 flex h-7 w-max max-w-full items-center gap-2 whitespace-nowrap rounded-full px-2 py-1 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted disabled:opacity-50'

export function AccountPropertyEditor({
  account,
  field,
  label,
  icon,
  children,
}: {
  account: AccountResponse
  field: EditableAccountProperty
  label: string
  icon: ComponentProps<typeof NavigationIcon>['icon']
  children: ReactNode
}) {
  const queryClient = useQueryClient()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isCreditLimit = field === 'credit_limit'
  const isInline = field === 'name' || isCreditLimit
  const initialValue = isCreditLimit
    ? account.credit_card?.credit_limit == null
      ? ''
      : formatCurrencyAmountForWire(account.credit_card.credit_limit, account.currency_code)
    : account.name
  const [draft, setDraft] = useState(initialValue)
  const inputRef = useRef<HTMLInputElement>(null)
  const [selection, setSelection] = useState<{
    start: number
    end: number
  } | null>(null)
  const composing = useRef(false)
  useLayoutEffect(() => {
    if (selection) inputRef.current?.setSelectionRange(selection.start, selection.end)
  }, [selection])
  const skipInlineBlur = useRef(false)
  const saving = useRef(false)
  const [setupCard, setSetupCard] = useState(false)
  const [closingDate, setClosingDate] = useState('')
  const [dueDate, setDueDate] = useState('')
  const content = (
    <>
      {field === 'currency_code' ? (
        <CurrencyFlag
          code={account.currency_code}
          variant="small"
          appearance="picker"
          className="size-4"
        />
      ) : (
        <NavigationIcon
          icon={icon}
          classicIcon={{
            name: Wallet01Icon,
            account_type: Layers01Icon,
            currency_code: Coins01Icon,
            card_network: Globe02Icon,
            credit_limit: CreditCardIcon,
          }[field]}
          size={16}
          strokeWidth={1.7}
          className="shrink-0 text-muted-foreground"
          aria-hidden
        />
      )}
      <span className="min-w-0 truncate">{children}</span>
    </>
  )

  async function save(data: AccountUpdateRequest) {
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setError(null)
    try {
      const response = await updateAccountAccountsAccountIdPut(account.id, data)
      if (!response.success) throw new Error(response.message)
      if (response.account) {
        queryClient.setQueryData(
          getGetAccountAccountsAccountIdGetQueryKey(account.id),
          response.account
        )
      }
      setOpen(false)
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: getListAccountsAccountsGetQueryKey(),
        }),
        queryClient.invalidateQueries({ queryKey: ['accounts', account.id] }),
        invalidateLedgerDerivedQueries(queryClient),
      ])
    } catch (cause) {
      const detail = cause instanceof ApiError ? (cause.body as { detail?: unknown })?.detail : null
      toast.error(
        typeof detail === 'string'
          ? detail
          : cause instanceof Error
            ? cause.message
            : 'Could not save account. Try again.'
      )
    } finally {
      saving.current = false
      setBusy(false)
    }
  }

  function startInlineEdit() {
    skipInlineBlur.current = false
    setDraft(isCreditLimit ? groupCurrencyAmountInput(initialValue) : initialValue)
    setError(null)
    setOpen(true)
  }

  function changeInlineDraft(input: HTMLInputElement) {
    if (!isCreditLimit || composing.current) {
      setDraft(input.value)
      return
    }
    const formatted = groupCurrencyAmountInput(input.value)
    const mapPosition = (position: number) => {
      const count = input.value.slice(0, position).replace(/,/g, '').length
      let cursor = 0
      let remaining = count
      while (cursor < formatted.length && remaining > 0) {
        if (formatted[cursor] !== ',') remaining -= 1
        cursor += 1
      }
      return cursor
    }
    setSelection({
      start: mapPosition(input.selectionStart ?? input.value.length),
      end: mapPosition(input.selectionEnd ?? input.value.length),
    })
    setDraft(formatted)
  }

  async function commitInline() {
    if (skipInlineBlur.current || saving.current) return
    if (isCreditLimit) {
      const amount = draft.trim() ? currencyAmountInputToWire(draft, account.currency_code) : null
      if ((draft.trim() && amount === null) || (amount !== null && Number(amount) < 0)) {
        toast.error(
          `Enter a non-negative credit limit with at most ${currencyMinorUnits(account.currency_code)} decimal places.`
        )
        return
      }
      if ((amount ?? '') === initialValue) {
        setOpen(false)
        return
      }
      await save({ credit_card: { credit_limit: amount } })
      return
    }
    if (!draft.trim()) {
      setError('Enter an account name.')
      return
    }
    if (draft.trim() === account.name) {
      setOpen(false)
      return
    }
    await save({ name: draft.trim() })
  }

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2" aria-busy={busy}>
      {isInline ? (
        open ? (
          <div className="-my-1 flex h-7 min-w-0 items-center gap-2">
            <NavigationIcon
              icon={icon}
              size={16}
              strokeWidth={1.7}
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
            <input
              ref={inputRef}
              autoFocus
              type="text"
              aria-label={isCreditLimit ? 'Credit limit' : 'Account name'}
              aria-invalid={Boolean(error)}
              value={draft}
              maxLength={isCreditLimit ? 32 : 255}
              inputMode={isCreditLimit ? 'decimal' : undefined}
              disabled={busy}
              className={metaPillInputClassName(
                Boolean(draft),
                'min-w-[2ch] max-w-full flex-none [field-sizing:content] text-sm font-normal'
              )}
              onFocus={(event) => event.currentTarget.select()}
              onChange={(event) => changeInlineDraft(event.currentTarget)}
              onCompositionStart={() => {
                composing.current = true
              }}
              onCompositionEnd={(event) => {
                composing.current = false
                changeInlineDraft(event.currentTarget)
              }}
              onBlur={() => {
                void commitInline()
              }}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing || event.keyCode === 229) return
                const input = event.currentTarget
                const caret = input.selectionStart
                if (isCreditLimit && caret !== null && caret === input.selectionEnd) {
                  // Delete through a generated separator instead of immediately restoring it.
                  if (event.key === 'Backspace' && caret > 1 && input.value[caret - 1] === ',') {
                    input.setSelectionRange(caret - 2, caret)
                  } else if (event.key === 'Delete' && input.value[caret] === ',') {
                    input.setSelectionRange(caret, caret + 2)
                  }
                }
                if (event.key === 'Enter') {
                  event.preventDefault()
                  event.currentTarget.blur()
                } else if (event.key === 'Escape') {
                  event.preventDefault()
                  skipInlineBlur.current = true
                  setDraft(initialValue)
                  setError(null)
                  setOpen(false)
                }
              }}
            />
            {isCreditLimit && <span className="shrink-0 text-xs">{account.currency_code}</span>}
          </div>
        ) : (
          <button
            type="button"
            aria-label={isCreditLimit ? 'Edit credit limit' : 'Edit account'}
            disabled={busy}
            className={triggerClassName}
            onClick={startInlineEdit}
          >
            {content}
          </button>
        )
      ) : field === 'currency_code' ? (
        <CurrencyPicker
          id={id}
          value={account.currency_code}
          currencyCodes={currencyCodes}
          variant="settings"
          ariaLabel={`Edit ${label.toLowerCase()}`}
          contentAlign="start"
          disabled={busy}
          trigger={content}
          triggerClassName={triggerClassName}
          onValueChange={(value) => {
            if (value !== account.currency_code) void save({ currency_code: value })
          }}
        />
      ) : (
        <Popover
          open={open}
          onOpenChange={(next) => {
            if (busy) return
            setOpen(next)
            if (next) {
              setDraft(initialValue)
              setSetupCard(false)
              setError(null)
            }
          }}
        >
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`Edit ${label.toLowerCase()}`}
              disabled={busy}
              className={triggerClassName}
            >
              {content}
            </button>
          </PopoverTrigger>
          <VestrySelectionMenuContent
            align="start"
            className={setupCard ? 'w-64 p-3' : 'pt-1 pb-1'}
          >
            {field === 'account_type' ? (
              setupCard ? (
                <form
                  className="space-y-3"
                  onSubmit={(event) => {
                    event.preventDefault()
                    if (!closingDate || !dueDate || dueDate <= closingDate) {
                      setError('Choose a statement date and a later payment due date.')
                      return
                    }
                    void save({
                      account_type: 'credit_card',
                      credit_card: {
                        closing_date: closingDate,
                        due_date: dueDate,
                      },
                    })
                  }}
                >
                  <div className="space-y-1">
                    <p className="text-xs text-muted-foreground">Statement date</p>
                    <VestryDatePicker
                      ariaLabel="Statement date"
                      value={closingDate}
                      onChange={setClosingDate}
                      disabled={busy}
                    />
                  </div>
                  <div className="space-y-1">
                    <p className="text-xs text-muted-foreground">Payment due date</p>
                    <VestryDatePicker
                      ariaLabel="Payment due date"
                      value={dueDate}
                      onChange={setDueDate}
                      disabled={busy}
                    />
                  </div>
                  <Button type="submit" disabled={busy}>
                    Save
                  </Button>
                </form>
              ) : (
                ACCOUNT_KIND_OPTIONS.map((option) => (
                  <VestrySelectionMenuOption
                    key={option.value}
                    label={option.value === 'asset' ? 'Asset' : option.label}
                    selected={account.type === option.value}
                    disabled={busy}
                    onSelect={() => {
                      if (option.value === account.type) {
                        setOpen(false)
                        return
                      }
                      if (option.value === 'credit_card') {
                        setSetupCard(true)
                        return
                      }
                      void save({ account_type: option.value })
                    }}
                  />
                ))
              )
            ) : (
              CARD_NETWORK_OPTIONS.map((option) => (
                <VestrySelectionMenuOption
                  key={option.value}
                  label={option.label}
                  selected={account.card_network === option.value}
                  disabled={busy}
                  onSelect={() => {
                    if (option.value === account.card_network) {
                      setOpen(false)
                      return
                    }
                    void save({ card_network: option.value })
                  }}
                />
              ))
            )}
            {error && (
              <p role="alert" className="mt-2 text-xs text-destructive">
                {error}
              </p>
            )}
          </VestrySelectionMenuContent>
        </Popover>
      )}
      {error && (isInline || field === 'currency_code' || !open) && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
