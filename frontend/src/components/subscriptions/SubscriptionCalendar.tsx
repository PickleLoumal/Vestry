import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { VestryCalendarMonthHeader } from '@/components/ui/VestryCalendarMonthHeader'
import {
  Calendar,
  CalendarDayButton,
  calendarEnlargedClassName,
  calendarEnlargedClassNames,
} from '@/components/ui/calendar'
import type {
  AccountResponse,
  InstallmentResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'
import {
  type ComponentProps,
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useMemo,
} from 'react'
import type { MonthCaptionProps } from 'react-day-picker'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import {
  dateKeysToLocalDates,
  toCalendarDateKey,
} from './subscriptionCalendarUtils'
import './subscription-calendar.css'

export type InstallmentCalendarEntry = Pick<
  InstallmentResponse,
  'id' | 'name'
> & {
  paymentNumber: number | null
  account: Pick<AccountResponse, 'id' | 'name' | 'card_network'>
}

type CalendarEntries = {
  subscriptionsByDate: ReadonlyMap<string, readonly SubscriptionResponse[]>
  installmentsByDate?: ReadonlyMap<string, readonly InstallmentCalendarEntry[]>
}

const CalendarEntriesContext = createContext<CalendarEntries>({
  subscriptionsByDate: new Map(),
})

// Keep the component type stable as occurrence data refreshes. Remounting the day
// discards the pre-selection transform, so the fan jumps to its final position.
function SubscriptionCalendarDayButton(
  props: ComponentProps<typeof CalendarDayButton>,
) {
  const { subscriptionsByDate, installmentsByDate } = useContext(
    CalendarEntriesContext,
  )
  const subscriptions =
    subscriptionsByDate.get(toCalendarDateKey(props.day.date)) ?? []
  const installments =
    installmentsByDate?.get(toCalendarDateKey(props.day.date)) ?? []
  const count = subscriptions.length + installments.length
  const visibleSubscriptions = subscriptions.slice(
    0,
    installments.length ? 1 : 2,
  )
  const visibleInstallments = installments.slice(
    0,
    2 - visibleSubscriptions.length,
  )
  return (
    <CalendarDayButton
      {...props}
      appearance="tile"
      className="subscription-calendar-day"
      tileFooter={
        <span
          data-calendar-icons={Math.min(count, 2)}
          className="relative flex items-center justify-center -space-x-1"
        >
          {visibleSubscriptions.map((sub, index) => (
            <SubscriptionBrandMark
              key={`${sub.id}-${index}`}
              name={sub.name}
              sourceUrl={sub.source_url}
              iconSource={sub.icon_source}
              iconUrl={sub.icon_url}
              size="sm"
              className="subscription-calendar-brand size-5"
            />
          ))}
          {visibleInstallments.map((installment) => (
            <span
              key={`installment:${installment.id}:${installment.paymentNumber}`}
              title={installment.name}
              className="subscription-calendar-brand flex size-5 shrink-0 items-center justify-center"
            >
              <AccountCardThumbnail account={installment.account} width={20} />
            </span>
          ))}
          {count > 2 ? (
            <span
              data-day-overflow
              className="vestry-fluid-label absolute -bottom-1 -right-1 px-1"
            >
              +{count - 2}
            </span>
          ) : null}
        </span>
      }
    />
  )
}

/** Shared date tiles and navigation; each workspace owns its occurrence data and selection. */
export function SubscriptionCalendar({
  month,
  onMonthChange,
  selected,
  onSelect,
  today,
  subscriptionsByDate,
  installmentsByDate,
  meta,
}: {
  month: Date
  onMonthChange: (month: Date) => void
  selected?: Date
  onSelect: (date: Date) => void
  today: Date
  subscriptionsByDate: ReadonlyMap<string, readonly SubscriptionResponse[]>
  installmentsByDate?: ReadonlyMap<string, readonly InstallmentCalendarEntry[]>
  meta?: ReactNode
}) {
  const currentMonth = useMemo(
    () => new Date(today.getFullYear(), today.getMonth(), 1),
    [today],
  )
  const marked = useMemo(
    () =>
      dateKeysToLocalDates(
        new Set([
          ...subscriptionsByDate.keys(),
          ...(installmentsByDate?.keys() ?? []),
        ]),
      ),
    [subscriptionsByDate, installmentsByDate],
  )
  const MonthCaption = useCallback(
    (props: MonthCaptionProps) => (
      <VestryCalendarMonthHeader
        {...props}
        labelClassName="vestry-type-normal font-sans text-[14px] font-normal"
        currentMonth={currentMonth}
        meta={meta}
        onReturnToCurrentMonth={() => {
          onMonthChange(currentMonth)
          onSelect(today)
        }}
      />
    ),
    [currentMonth, meta, onMonthChange, onSelect, today],
  )

  return (
    <CalendarEntriesContext.Provider
      value={{ subscriptionsByDate, installmentsByDate }}
    >
      <Calendar
        mode="single"
        month={month}
        onMonthChange={onMonthChange}
        selected={selected}
        onSelect={(date) => {
          if (date) {
            if (
              date.getFullYear() !== month.getFullYear() ||
              date.getMonth() !== month.getMonth()
            ) {
              onMonthChange(new Date(date.getFullYear(), date.getMonth(), 1))
            }
            onSelect(date)
          }
        }}
        today={today}
        weekStartsOn={1}
        showOutsideDays
        modifiers={{ marked }}
        labels={{
          labelDayButton: (date, modifiers) => {
            const dateKey = toCalendarDateKey(date)
            const count =
              (subscriptionsByDate.get(dateKey)?.length ?? 0) +
              (installmentsByDate?.get(dateKey)?.length ?? 0)
            const label = new Intl.DateTimeFormat('en-HK', {
              weekday: 'long',
              day: 'numeric',
              month: 'short',
            }).format(date)
            return [
              label,
              count
                ? `${count} ${count === 1 ? 'charge' : 'charges'}`
                : 'no charges',
              modifiers.today && 'today',
              modifiers.selected && 'selected',
            ]
              .filter(Boolean)
              .join(', ')
          },
        }}
        components={{
          Nav: () => <></>,
          MonthCaption,
          DayButton: SubscriptionCalendarDayButton,
        }}
        className={`vestry-type-normal ${calendarEnlargedClassName}`}
        classNames={{
          ...calendarEnlargedClassNames,
          weekdays: 'flex pb-2',
          week: 'mt-2 flex w-full gap-1.5',
          day: 'relative flex-1 h-[68px] min-w-0 p-0',
        }}
      />
    </CalendarEntriesContext.Provider>
  )
}
