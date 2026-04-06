import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Calendar } from '@/components/ui/calendar'
import { Field, FieldContent, FieldDescription, FieldLabel } from '@/components/ui/field'

const REFERENCE_MONTH = new Date(2026, 0, 1)

function parseDayOfMonth(value: string): number | null {
  const trimmed = value.trim()
  if (!trimmed) return null
  const day = Number.parseInt(trimmed, 10)
  if (!Number.isInteger(day) || day < 1 || day > 31) return null
  return day
}

function toReferenceDate(day: number | null): Date | undefined {
  if (day == null) return undefined
  return new Date(2026, 0, day)
}

type MonthlyDayPickerFieldProps = {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  description?: string
  emptyLabel?: string
}

export function MonthlyDayPickerField({
  id,
  label,
  value,
  onChange,
  description,
  emptyLabel = 'No day selected',
}: MonthlyDayPickerFieldProps) {
  const selectedDay = parseDayOfMonth(value)
  const selectedDate = toReferenceDate(selectedDay)

  return (
    <Field className="gap-3">
      <FieldLabel>{label}</FieldLabel>
      <FieldContent>
        <div
          id={id}
          className="flex items-start justify-between gap-3 rounded-lg border border-border bg-background px-3 py-2"
        >
          <div className="flex flex-col gap-0.5">
            <div className="text-sm font-medium text-foreground">
              {selectedDay != null ? `Every month on day ${selectedDay}` : emptyLabel}
            </div>
            <div className="text-xs text-muted-foreground">
              Stored as a recurring day-of-month, not a one-off calendar date.
            </div>
          </div>
          {selectedDay != null ? (
            <Button type="button" variant="outline" size="sm" onClick={() => onChange('')}>
              Clear
            </Button>
          ) : null}
        </div>
        <Card className="w-fit overflow-hidden">
          <CardContent className="p-0">
            <Calendar
              mode="single"
              month={REFERENCE_MONTH}
              selected={selectedDate}
              onSelect={(date) => onChange(date ? String(date.getDate()) : '')}
              hideNavigation
              showOutsideDays={false}
              className="p-3 [&_.rdp-month_caption]:hidden [&_.rdp-weekdays]:hidden"
            />
          </CardContent>
        </Card>
        {description ? <FieldDescription>{description}</FieldDescription> : null}
      </FieldContent>
    </Field>
  )
}
