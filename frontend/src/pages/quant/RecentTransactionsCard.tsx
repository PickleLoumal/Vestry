import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn, formatCurrency } from '@/lib/utils'
import { format, parseISO } from 'date-fns'
import { Filter, Search } from 'lucide-react'
import { useMemo, useState } from 'react'

function txMethodLabel(tx: TransactionResponse): string {
  if (tx.type === 'transfer') return 'Transfer'
  if (tx.type === 'income') return 'Income'
  return 'Expense'
}

function formatTxDate(iso: string): string {
  try {
    return format(parseISO(iso), 'MMM d, yyyy')
  } catch {
    return iso
  }
}

function signedAmountBase(tx: TransactionResponse): number {
  if (tx.type === 'expense') return -Math.abs(tx.amount_base)
  if (tx.type === 'income') return Math.abs(tx.amount_base)
  return tx.amount_base
}

function TransactionTableRow({ tx }: { tx: TransactionResponse }) {
  const signed = signedAmountBase(tx)
  const trendClass =
    signed < 0 ? 'text-red-600' : signed > 0 ? 'text-emerald-600' : 'text-foreground'

  return (
    <TableRow className="border-zinc-100/90 hover:bg-zinc-50/60">
      <TableCell className="max-w-[200px] px-0 py-4 pr-4">
        <div className="flex flex-col gap-0.5">
          <span className="truncate font-normal text-foreground">{tx.description}</span>
          <span className="truncate text-xs text-muted-foreground md:hidden">
            {tx.category_path ?? tx.category_name ?? '—'}
          </span>
        </div>
      </TableCell>
      <TableCell className="whitespace-nowrap px-0 py-4 pr-4 text-muted-foreground">
        {formatTxDate(tx.date)}
      </TableCell>
      <TableCell className="hidden px-0 py-4 pr-4 md:table-cell">
        <span className="text-muted-foreground">{txMethodLabel(tx)}</span>
      </TableCell>
      <TableCell className="hidden max-w-[140px] truncate px-0 py-4 pr-4 text-muted-foreground lg:table-cell">
        {tx.category_path ?? tx.category_name ?? '—'}
      </TableCell>
      <TableCell className={cn('px-0 py-4 pr-4 tabular-nums font-normal', trendClass)}>
        {formatCurrency(signed)}
      </TableCell>
    </TableRow>
  )
}

function RecentTransactionsCardInner({
  rows,
  isLoading,
}: {
  rows: TransactionResponse[]
  isLoading: boolean
}) {
  const [query, setQuery] = useState('')

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return rows
    return rows.filter((tx) => {
      const cat = (tx.category_path ?? tx.category_name ?? tx.category ?? '').toLowerCase()
      return (
        tx.description.toLowerCase().includes(q) ||
        tx.source_account.toLowerCase().includes(q) ||
        tx.destination_account.toLowerCase().includes(q) ||
        cat.includes(q)
      )
    })
  }, [rows, query])

  return (
    <Card className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]">
      <div className="flex h-[29px] w-full shrink-0 items-center px-1 pr-[30px]">
        <span className="text-xs font-normal text-muted-foreground">Recent transactions</span>
      </div>
      <Card className="min-w-0 overflow-hidden rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
        <CardHeader className="flex flex-col items-stretch justify-end gap-4 px-5 pb-4 pt-5 sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[140px] flex-1 sm:w-[220px] sm:flex-none">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden
              />
              <Input
                placeholder="Search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="h-10 rounded-lg border-zinc-200/80 bg-white pl-9 text-sm shadow-[0_1px_2px_rgba(0,0,0,0.02)]"
                aria-label="Filter transactions"
              />
            </div>
            <Button
              variant="outline"
              size="sm"
              type="button"
              className="h-10 rounded-lg border-zinc-200/80 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.02)]"
            >
              <Filter />
              Filter
            </Button>
          </div>
        </CardHeader>
        <CardContent className="px-5 pb-5 pt-0">
          {isLoading ? (
            <Skeleton className="h-[280px] w-full rounded-lg bg-zinc-100" />
          ) : rows.length === 0 ? (
            <div className="flex h-40 items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-zinc-50/50 text-sm text-muted-foreground">
              No transactions yet.
            </div>
          ) : (
            <Table className="table-fixed text-[13px]">
              <TableHeader>
                <TableRow className="border-zinc-200/70 hover:bg-transparent">
                  <TableHead className="h-10 w-[30%] px-0 pr-4 text-xs font-normal text-muted-foreground">
                    Description
                  </TableHead>
                  <TableHead className="h-10 w-[17%] whitespace-nowrap px-0 pr-4 text-xs font-normal text-muted-foreground">
                    Date
                  </TableHead>
                  <TableHead className="hidden h-10 w-[14%] px-0 pr-4 text-xs font-normal text-muted-foreground md:table-cell">
                    Method
                  </TableHead>
                  <TableHead className="hidden h-10 w-[22%] px-0 pr-4 text-xs font-normal text-muted-foreground lg:table-cell">
                    Category
                  </TableHead>
                  <TableHead className="h-10 w-[17%] px-0 text-xs font-normal text-muted-foreground">
                    Amount
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((tx) => (
                  <TransactionTableRow key={tx.id} tx={tx} />
                ))}
              </TableBody>
            </Table>
          )}
          {!isLoading && filtered.length === 0 && rows.length > 0 ? (
            <p className="mt-3 text-center text-sm text-muted-foreground">
              No rows match your search.
            </p>
          ) : null}
        </CardContent>
      </Card>
    </Card>
  )
}

export function RecentTransactionsCard({ className }: { className?: string }) {
  const { data, isLoading } = useTransactionsList({ page: 1, limit: 25 })
  const rows = data?.transactions ?? []

  return (
    <div className={className}>
      <RecentTransactionsCardInner rows={rows} isLoading={isLoading} />
    </div>
  )
}
