import type { ReactNode } from 'react'
import {
  Tick02Icon,
  WalletCardsIcon,
  PieChartIcon,
  Cash01Icon,
  CreditCardIcon,
  PercentIcon,
  Calendar03Icon,
  RepeatIcon,
  Clock01Icon,
  Settings01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { useInstallments } from '@/components/installments/api'
import {
  useTransaction,
  useTransactionAccounts,
  useTransactionsList,
} from '@/components/transactions/api'
import { useCategories } from '@/features/categories/hooks'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
import {
  CategoryPathPreview,
  DetailPropertyRow,
  ReviewDetailSection,
} from '@/components/transactions/review-detail'
import { DetailTreePreview } from '@/components/transactions/review-detail/CategoryPathPreview'
import { DetailPropertyIcon } from '@/components/transactions/review-detail/DetailPropertyRow'
import { MoneyParts } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME } from '@/components/ui/OverviewKpiCard'
import { dateFromLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import type { InstallmentResponse, Notification } from '@/shared/api/generated/model'
import './installment-notification.css'

const completionAccent = (finalPayment: boolean) =>
  finalPayment ? 'bg-[#d5ac45] dark:bg-[#dfb84f]' : 'bg-[#40a876]'

function CompletedMark({
  current = false,
  finalPayment = false,
}: { current?: boolean; finalPayment?: boolean }) {
  return (
    <HugeiconsIcon
      icon={Tick02Icon}
      size={14}
      strokeWidth={3}
      className={`shrink-0 rounded-full p-[1.3125px] text-white ${current ? completionAccent(finalPayment) : 'bg-[#939399] dark:bg-[#55555b]'}`}
      aria-hidden
    />
  )
}

const dateLabel = (date: string) =>
  dateFromLocalDateKey(date).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })

function Amount({
  amount,
  currency,
  className,
}: { amount: number; currency: string; className?: string }) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={currencyMoneyOptions(currency)}
      className={className}
    />
  )
}

function Fact({
  label,
  icon,
  children,
}: { label: string; icon: IconSvgElement; children: ReactNode }) {
  return (
    <DetailPropertyRow
      label={label}
      icon={<HugeiconsIcon icon={icon} size={14} strokeWidth={1.7} />}
    >
      <div className="px-1">{children}</div>
    </DetailPropertyRow>
  )
}

function AmountTreeNode({
  label,
  amount,
  currency,
  icon,
  amountClassName = '',
}: {
  label: string
  amount: number
  currency: string
  icon: IconSvgElement
  amountClassName?: string
}) {
  return (
    <>
      <DetailPropertyIcon label={label} icon={<HugeiconsIcon icon={icon} size={14} strokeWidth={1.7} />} />
      <span aria-label={label} className={`min-w-0 text-foreground ${amountClassName}`}>
        <Amount amount={amount} currency={currency} />
      </span>
    </>
  )
}

const statusLabels = {
  active: 'Active',
  completed: 'Completed',
  cancelled: 'Cancelled',
  needs_repair: 'Needs review',
}
const frequencyLabels = { weekly: 'Weekly', monthly: 'Monthly', yearly: 'Yearly' }

/** Current contract dates and progress; historical journal activity is separate. */
function InstallmentSchedule({
  plan,
  eventSequence,
  finalPayment,
}: { plan: InstallmentResponse; eventSequence?: number | null; finalPayment: boolean }) {
  const schedule = [...(plan.schedule ?? [])].sort((a, b) => b.sequence - a.sequence)
  const progress =
    plan.installments_total > 0
      ? Math.min(100, Math.max(0, (plan.installments_paid / plan.installments_total) * 100))
      : 0
  if (!schedule.length) return null
  return (
    <section className="mt-9" aria-label="Installment schedule">
      <div className="mb-5 flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium">Timeline</h2>
        <span className="flex items-center gap-2 text-xs tabular-nums text-muted-foreground">
          <span
            role="progressbar"
            aria-label="Installment progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
            aria-valuetext={`${plan.installments_paid} of ${plan.installments_total} recorded`}
            className="h-1 w-16 overflow-hidden rounded-full bg-border-strong"
          >
            <span
              className={`block h-full rounded-full ${completionAccent(finalPayment)}`}
              style={{ width: `${progress}%` }}
            />
          </span>
          {plan.installments_paid} / {plan.installments_total}
        </span>
      </div>
      <ol className="installment-notification-timeline">
        {schedule.map((period) => {
          const recorded = period.sequence <= plan.installments_paid
          const state = recorded
            ? 'Recorded'
            : plan.status === 'cancelled'
              ? 'Cancelled'
              : plan.status === 'needs_repair'
                ? 'Needs review'
                : 'Scheduled'
          return (
            <li
              key={period.sequence}
              data-recorded={recorded}
              className={recorded ? undefined : 'text-muted-foreground'}
              aria-current={period.sequence === eventSequence ? 'step' : undefined}
            >
              <span className="installment-notification-node" aria-label={state}>
                {recorded ? (
                  <CompletedMark
                    current={period.sequence === eventSequence}
                    finalPayment={finalPayment}
                  />
                ) : (
                  <span className="installment-notification-open-node" />
                )}
              </span>
              <div className="vestry-type-detail flex min-w-0 items-baseline justify-between gap-4 pb-4">
                <div className="flex min-w-0 items-baseline gap-2">
                  <time
                    dateTime={period.due_date}
                    className="truncate font-medium"
                    title={dateLabel(period.due_date)}
                  >
                    {dateLabel(period.due_date)}
                  </time>
                  <span className="shrink-0 tabular-nums text-muted-foreground">
                    #{period.sequence}
                  </span>
                </div>
                <div className="flex shrink-0 items-baseline gap-2 whitespace-nowrap">
                  <Amount amount={period.principal} currency={period.currency} />
                  {period.fee > 0 && (
                    <span className="text-muted-foreground" aria-label="Fee">
                      +<Amount amount={period.fee} currency={period.currency} />
                    </span>
                  )}
                </div>
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

function PlanSummary({ plan }: { plan: InstallmentResponse }) {
  const accounts = useTransactionAccounts()
  const categories = useCategories()
  const account = accounts.data?.source_accounts.find(
    (candidate) => candidate.id === plan.account_id
  )
  const category = categories.data?.items.find((candidate) => candidate.id === plan.category_id)
  const categoryPath = category?.full_path.split(/\s*[>/]\s*/).filter(Boolean) ?? []
  const categoryParent = categoryPath.slice(0, -1).join(' / ')
  return (
    <aside aria-label="Current installment plan" className="min-w-0">
      {(accounts.isPending || categories.isPending) && (
        <span hidden data-notification-detail-loading />
      )}
      <ReviewDetailSection id="installment-properties-title" title="Properties">
        <dl className="space-y-0.5">
          <Fact label="Status" icon={Clock01Icon}>
            {statusLabels[plan.status]}
          </Fact>
          <Fact label="Account" icon={WalletCardsIcon}>
            {account ? (
              <VestryAccountPill
                value={account.name}
                accountName={account.name}
                cardLast4={account.card_last4}
                network={account.card_network}
                leading={<AccountCardThumbnail account={account} width={20} />}
                variant="account"
                size="sm"
                className="rounded-none border-0 bg-transparent"
                style={{ paddingInline: 0, paddingBlock: 0 }}
              />
            ) : (
              <span className="text-muted-foreground">
                {accounts.isPending ? 'Loading…' : 'Account unavailable'}
              </span>
            )}
          </Fact>
          <Fact label="Frequency" icon={RepeatIcon}>
            {frequencyLabels[plan.frequency]}
          </Fact>
          {plan.status === 'active' && plan.next_due_date && (
            <Fact label="Next due" icon={Calendar03Icon}>
              <time dateTime={plan.next_due_date}>{dateLabel(plan.next_due_date)}</time>
            </Fact>
          )}
          <Fact label="Auto-post" icon={Settings01Icon}>
            Auto-post {plan.auto_post ? 'on' : 'off'}
          </Fact>
        </dl>
        {plan.notes && (
          <p className="mt-6 whitespace-pre-wrap break-words text-[13px] leading-6 text-muted-foreground">
            {plan.notes}
          </p>
        )}
      </ReviewDetailSection>
      <ReviewDetailSection id="installment-amounts-title" title="Amounts" className="mt-8">
        <dl className="space-y-0.5">
          <Fact label="Remaining" icon={PieChartIcon}>
            <Amount amount={plan.remaining_amount} currency={plan.currency} />
          </Fact>
        </dl>
        <DetailTreePreview
          className="px-0"
          parent={
            <AmountTreeNode
              label="Total"
              amountClassName="pl-0.5"
              amount={plan.repayment_total}
              currency={plan.currency}
              icon={Cash01Icon}
            />
          }
          leaves={[
            ...(plan.principal_total != null && plan.fee_total > 0
              ? [
                  {
                    id: 'principal',
                    content: (
                      <AmountTreeNode
                        label="Principal"
                        amount={plan.principal_total}
                        currency={plan.currency}
                        icon={CreditCardIcon}
                      />
                    ),
                  },
                ]
              : []),
            {
              id: 'fees',
              content: (
                <AmountTreeNode
                  label="Fees"
                  amount={plan.fee_total}
                  currency={plan.currency}
                  icon={PercentIcon}
                />
              ),
            },
          ]}
        />
      </ReviewDetailSection>
      <ReviewDetailSection id="installment-category-title" title="Category" className="mt-8">
        {category ? (
          <CategoryPathPreview
            className="px-0"
            category={{ name: category.name, path: categoryPath }}
            parentSlot={
              categoryParent ? (
                <>
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    <CategoryTreeMarker color={defaultColorForName(categoryParent)} group />
                  </span>
                  <span className="min-w-0 truncate font-medium text-foreground">
                    {categoryParent}
                  </span>
                </>
              ) : undefined
            }
          />
        ) : (
          <p className="px-1 text-[13px] text-muted-foreground">
            {categories.isPending
              ? 'Loading…'
              : plan.category_id
                ? 'Category unavailable'
                : 'Uncategorized'}
          </p>
        )}
      </ReviewDetailSection>
    </aside>
  )
}

export default function InstallmentNotificationDetails({ item }: { item: Notification }) {
  const timezone = useProfileTimezone()
  const plans = useInstallments()
  const transactionId = new URLSearchParams(item.href.split('?')[1]).get('transaction_id')
  const transaction = useTransaction(transactionId)
  const plan = plans.data?.items.find((candidate) => candidate.id === item.source_id)
  const posted = transaction.data
  const entryLabel =
    posted?.installment_kind === 'charge'
      ? 'Principal posted'
      : posted?.installment_kind === 'fee'
        ? 'Fee posted'
        : 'Installment posted'
  const currency =
    posted?.original_amount != null && posted.original_currency
      ? posted.original_currency
      : (posted?.currency ?? item.payment_currency)
  const amount =
    posted?.original_amount != null && posted.original_currency
      ? posted.original_amount
      : (posted?.amount ?? item.payment_amount)
  const sequence = posted?.installment_payment_number
  const eventTotal = posted?.installment_payments_total ?? plan?.installments_total
  const finalPayment = sequence != null && sequence > 0 && sequence === eventTotal
  const loadFee = Boolean(
    item.source_id && posted?.date && sequence != null && posted.installment_kind === 'charge'
  )
  const postedFees = useTransactionsList({
    installmentId: item.source_id ?? undefined,
    startDate: posted?.date,
    endDate: posted?.date,
    allPages: true,
    enabled: loadFee,
  })
  const feeEntry = loadFee
    ? postedFees.data?.transactions.find(
        (candidate) =>
          candidate.installment_kind === 'fee' && candidate.installment_payment_number === sequence
      )
    : undefined
  const feeCurrency =
    feeEntry?.original_amount != null && feeEntry.original_currency
      ? feeEntry.original_currency
      : feeEntry?.currency
  const feeAmount =
    feeEntry?.original_amount != null && feeEntry.original_currency
      ? feeEntry.original_amount
      : feeEntry?.amount
  const loading =
    plans.isPending ||
    (Boolean(transactionId) && transaction.isPending) ||
    (loadFee && postedFees.isPending)

  return (
    <article className="installment-notification">
      {loading && <span hidden data-notification-detail-loading />}
      {transaction.isError && (
        <p role="alert" className="mb-4 flex items-center gap-2 text-[13px] text-muted-foreground">
          Could not load transaction details.
          <Button
            type="button"
            size="xs"
            variant="ghost"
            disabled={transaction.isFetching}
            onClick={() => void transaction.refetch()}
          >
            Retry transaction
          </Button>
        </p>
      )}
      <header>
        <h1 className="text-xl font-medium tracking-[var(--vestry-type-title-tracking)] text-foreground">
          {plan?.name ?? item.title}
        </h1>
        <time dateTime={item.occurred_at} className="mt-3 block text-xs text-muted-foreground">
          {new Date(item.occurred_at).toLocaleString(undefined, {
            timeZone: timezone,
            dateStyle: 'medium',
            timeStyle: 'short',
          })}
        </time>
      </header>
      <div className="installment-notification-layout mt-8">
        <div className="min-w-0">
          <section aria-label="Posted installment">
            <div className="flex flex-wrap items-center justify-between gap-3 text-[13px]">
              <span className="flex items-center gap-2 text-muted-foreground">
                <CompletedMark current finalPayment={finalPayment} />
                {entryLabel}
              </span>
              {sequence != null && (
                <span className="tabular-nums text-muted-foreground">
                  {sequence}
                  {posted?.installment_payments_total != null
                    ? ` / ${posted.installment_payments_total}`
                    : ''}
                </span>
              )}
            </div>
            {amount != null && currency ? (
              <div
                className={`mt-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 pb-1 ${OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME}`}
              >
                <Amount amount={amount} currency={currency} className="vestry-type-money" />
                {feeAmount != null && feeAmount > 0 && feeCurrency && (
                  <span className="vestry-type-detail whitespace-nowrap text-muted-foreground">
                    + <Amount amount={feeAmount} currency={feeCurrency} /> fee
                  </span>
                )}
              </div>
            ) : (
              <p className="mt-4 text-sm leading-6 text-muted-foreground">{item.body}</p>
            )}
          </section>
          {plan && (
            <InstallmentSchedule
              key={`${item.id}:${plan.id}`}
              plan={plan}
              eventSequence={sequence}
              finalPayment={finalPayment}
            />
          )}
          {transaction.isError && (
            <output className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
              Entry unavailable
              <Button variant="ghost" size="xs" onClick={() => void transaction.refetch()}>
                Retry
              </Button>
            </output>
          )}
        </div>
        {plan ? (
          <PlanSummary plan={plan} />
        ) : (
          !plans.isPending && (
            <output className="text-[13px] text-muted-foreground">
              {plans.isError ? (
                <>
                  Could not load this plan
                  <Button
                    className="mt-3"
                    variant="ghost"
                    size="xs"
                    onClick={() => void plans.refetch()}
                  >
                    Retry
                  </Button>
                </>
              ) : (
                'This installment plan is no longer available.'
              )}
            </output>
          )
        )}
      </div>
    </article>
  )
}
