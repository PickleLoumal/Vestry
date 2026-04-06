import { Badge, type BadgeProps } from '@/components/ui/badge'
import { Field, FieldContent, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/Input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn, formatCurrency } from '@/lib/utils'

export type BudgetScopeTableRow = {
  key: string
  label: string
  budget: number
  budgetInput: string
  spent: number
  remaining: number
  utilizationPct: number
  currency: string
  editable: boolean
  inputLabel: string
  statusLabel: string
  statusVariant: BadgeProps['variant']
  statusClassName?: string
  onBudgetInputChange?: (value: string) => void
}

type BudgetScopeTableProps = {
  rows: BudgetScopeTableRow[]
}

function formatMoney(amount: number, currency: string): string {
  return formatCurrency(amount, currency, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`
}

export function BudgetScopeTable({ rows }: BudgetScopeTableProps) {
  return (
    <Table>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="w-[20%]">Scope</TableHead>
          <TableHead className="w-[22%] text-right">Budget</TableHead>
          <TableHead className="text-right">Spent</TableHead>
          <TableHead className="text-right">Remaining</TableHead>
          <TableHead className="text-right">Utilization</TableHead>
          <TableHead className="text-right">Status</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.key}>
            <TableCell className="font-medium text-zinc-900">{row.label}</TableCell>
            <TableCell className="text-right">
              {row.editable && row.onBudgetInputChange ? (
                <Field className="items-end gap-2">
                  <FieldContent className="items-end gap-0">
                    <FieldLabel htmlFor={`budget-row-${row.key}`} className="sr-only">
                      {row.inputLabel}
                    </FieldLabel>
                    <Input
                      id={`budget-row-${row.key}`}
                      inputMode="decimal"
                      value={row.budgetInput}
                      onChange={(event) => row.onBudgetInputChange?.(event.target.value)}
                      placeholder="0.00"
                      className="h-9 max-w-[10rem] text-right tabular-nums"
                      aria-label={row.inputLabel}
                    />
                  </FieldContent>
                </Field>
              ) : (
                <span className="tabular-nums text-zinc-900">
                  {formatMoney(row.budget, row.currency)}
                </span>
              )}
            </TableCell>
            <TableCell className="text-right tabular-nums text-zinc-700">
              {formatMoney(row.spent, row.currency)}
            </TableCell>
            <TableCell
              className={cn(
                'text-right tabular-nums',
                row.remaining < 0 ? 'text-red-600' : 'text-emerald-700'
              )}
            >
              {formatMoney(row.remaining, row.currency)}
            </TableCell>
            <TableCell className="text-right tabular-nums text-zinc-700">
              {formatPercent(row.utilizationPct)}
            </TableCell>
            <TableCell className="text-right">
              <div className="flex justify-end">
                <Badge
                  variant={row.statusVariant}
                  className={cn('min-w-[7rem] justify-center', row.statusClassName)}
                >
                  {row.statusLabel}
                </Badge>
              </div>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
