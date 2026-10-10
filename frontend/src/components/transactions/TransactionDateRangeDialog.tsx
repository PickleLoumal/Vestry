import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Calendar } from '@/components/ui/calendar'
import {
  Dialog,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { dateFromLocalDateKey, formatCalendarDateKey } from '@/hooks/useLocalDateKey'
import { cn } from '@/lib/utils'
import { useMemo, useState } from 'react'
import type { DateRange } from 'react-day-picker'

interface TransactionDateRangeDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  startDate: string
  endDate: string
  onApply: (startDate: string, endDate: string) => void
}

function parseDateKey(value: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined
  const date = dateFromLocalDateKey(value)
  return formatCalendarDateKey(date) === value ? date : undefined
}

function oneMonthBefore(date: Date): Date {
  const targetMonth = new Date(date.getFullYear(), date.getMonth() - 1, 1)
  const finalDay = new Date(targetMonth.getFullYear(), targetMonth.getMonth() + 1, 0).getDate()
  targetMonth.setDate(Math.min(date.getDate(), finalDay))
  return targetMonth
}

function seedDraftRange(startDate: string, endDate: string) {
  const today = new Date()
  const initialStart = parseDateKey(startDate) ?? oneMonthBefore(today)
  const initialEnd = parseDateKey(endDate) ?? today
  return {
    draftStart: formatCalendarDateKey(initialStart),
    draftEnd: formatCalendarDateKey(initialEnd),
    calendarMonth: new Date(initialStart.getFullYear(), initialStart.getMonth(), 1),
  }
}

export function TransactionDateRangeDialog({
  open,
  onOpenChange,
  startDate,
  endDate,
  onApply,
}: TransactionDateRangeDialogProps) {
  const [draftStart, setDraftStart] = useState(startDate)
  const [draftEnd, setDraftEnd] = useState(endDate)
  const [calendarMonth, setCalendarMonth] = useState(() => {
    const today = new Date()
    return new Date(today.getFullYear(), today.getMonth() - 1, 1)
  })
  const [wasOpen, setWasOpen] = useState(open)

  // Seed drafts synchronously when the dialog opens so the two-month calendar
  // paints once with the correct range (avoids open → effect → second paint).
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      const seeded = seedDraftRange(startDate, endDate)
      setDraftStart(seeded.draftStart)
      setDraftEnd(seeded.draftEnd)
      setCalendarMonth(seeded.calendarMonth)
    }
  }

  const parsedStart = parseDateKey(draftStart)
  const parsedEnd = parseDateKey(draftEnd)
  const selectedRange = useMemo<DateRange | undefined>(() => {
    if (!parsedStart && !parsedEnd) return undefined
    return { from: parsedStart, to: parsedEnd }
  }, [parsedStart, parsedEnd])
  const rangeIsValid = Boolean(
    parsedStart && parsedEnd && parsedStart.getTime() <= parsedEnd.getTime()
  )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        className="max-h-[calc(100vh-2rem)] w-[min(92vw,56rem)] overflow-y-auto tracking-[-0.01em] [font-family:var(--font-family-sans)]"
        aria-describedby="transaction-date-range-description"
      >
        <DialogHeader className="px-5 pb-3 pt-5">
          <DialogTitle className="text-[14px] font-medium tracking-[-0.02em] text-foreground">
            Set date range
          </DialogTitle>
          <DialogDescription
            id="transaction-date-range-description"
            className="text-[13px] text-muted-foreground"
          >
            Choose the dates to include in the transaction period.
          </DialogDescription>
        </DialogHeader>

        <div className="px-5 pb-4 pt-1">
          <div className="grid grid-cols-2 gap-3">
            <label className="text-[11px] font-medium text-muted-foreground">
              From
              <input
                type="text"
                value={draftStart}
                onChange={(event) => setDraftStart(event.target.value)}
                placeholder="YYYY-MM-DD"
                autoComplete="off"
                spellCheck={false}
                aria-invalid={draftStart.length > 0 && !parsedStart}
                className={cn(
                  'mt-1.5 h-8 w-full rounded-[9px] border bg-background px-2.5 text-[13px] font-normal tabular-nums text-strong outline-none focus-visible:ring-2',
                  draftStart.length > 0 && !parsedStart
                    ? 'border-red-edge focus-visible:ring-red-edge/35'
                    : 'border-border focus-visible:ring-subtle/35'
                )}
              />
            </label>
            <label className="text-[11px] font-medium text-muted-foreground">
              To
              <input
                type="text"
                value={draftEnd}
                onChange={(event) => setDraftEnd(event.target.value)}
                placeholder="YYYY-MM-DD"
                autoComplete="off"
                spellCheck={false}
                aria-invalid={draftEnd.length > 0 && !parsedEnd}
                className={cn(
                  'mt-1.5 h-8 w-full rounded-[9px] border bg-background px-2.5 text-[13px] font-normal tabular-nums text-strong outline-none focus-visible:ring-2',
                  draftEnd.length > 0 && !parsedEnd
                    ? 'border-red-edge focus-visible:ring-red-edge/35'
                    : 'border-border focus-visible:ring-subtle/35'
                )}
              />
            </label>
          </div>

          <div className="mt-5 overflow-x-auto" data-testid="transaction-date-range-calendar">
            {open ? (
              <Calendar
                mode="range"
                month={calendarMonth}
                onMonthChange={setCalendarMonth}
                selected={selectedRange}
                onSelect={(nextRange) => {
                  setDraftStart(nextRange?.from ? formatCalendarDateKey(nextRange.from) : '')
                  setDraftEnd(nextRange?.to ? formatCalendarDateKey(nextRange.to) : '')
                }}
                numberOfMonths={2}
                weekStartsOn={1}
                showOutsideDays={false}
                className="w-full min-w-[680px] p-0 [--cell-size:2.75rem] [font-family:var(--font-family-sans)]"
                classNames={{
                  root: 'w-full',
                  months: 'relative grid w-full grid-cols-2 gap-10',
                  month: 'flex w-full flex-col gap-4',
                  month_caption: 'flex h-[--cell-size] w-full items-center justify-start',
                  caption_label: 'select-none text-[14px] font-medium text-strong',
                  table: 'w-full border-collapse',
                  weekday: 'flex-1 select-none text-[12px] font-normal text-subtle',
                  week: 'mt-1 flex w-full',
                  nav: 'absolute right-0 top-0 z-10 flex items-center gap-1',
                  range_start: 'bg-transparent',
                  range_middle: 'bg-transparent',
                  range_end: 'bg-transparent',
                }}
              />
            ) : null}
          </div>

          {!rangeIsValid && parsedStart && parsedEnd ? (
            <p className="mt-2 text-[11px] text-red-ink">
              The end date must follow the start date.
            </p>
          ) : null}
        </div>

        <DialogFooter className="gap-2 px-5 py-3 sm:space-x-0">
          <Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={!rangeIsValid}
            onClick={() => {
              if (!rangeIsValid) return
              onApply(draftStart, draftEnd)
            }}
          >
            Apply range
          </Button>
        </DialogFooter>
      </VestryLightDialogContent>
    </Dialog>
  )
}
