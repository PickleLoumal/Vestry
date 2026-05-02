import { useTransactionsList } from '@/components/transactions/api'
import type { TransactionResponse } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Badge } from '@/components/ui/badge'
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
import { Filter, MoreHorizontal, Search } from 'lucide-react'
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
    <TableRow>
      <TableCell className="max-w-[200px]">
        <div className="flex flex-col gap-0.5">
          <span className="truncate font-medium text-foreground">{tx.description}</span>
          <span className="truncate text-xs text-muted-foreground md:hidden">
            {tx.category_path ?? tx.category_name ?? '—'}
          </span>
        </div>
      </TableCell>
      <TableCell className="whitespace-nowrap text-muted-foreground">
        {formatTxDate(tx.date)}
      </TableCell>
      <TableCell className="hidden md:table-cell">
        <span className="text-muted-foreground">{txMethodLabel(tx)}</span>
      </TableCell>
      <TableCell className="hidden max-w-[140px] truncate text-muted-foreground lg:table-cell">
        {tx.category_path ?? tx.category_name ?? '—'}
      </TableCell>
      <TableCell className={cn('tabular-nums font-medium', trendClass)}>
        {formatCurrency(signed)}
      </TableCell>
      <TableCell className="hidden sm:table-cell">
        <Badge variant="secondary">Success</Badge>
      </TableCell>
      <TableCell className="text-right">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-10"
          aria-label="Row actions"
        >
          <MoreHorizontal />
        </Button>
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
    <Card>
      <CardHeader className="flex flex-col items-stretch justify-between gap-3 space-y-0 sm:flex-row sm:items-center">
        <CardTitle>Recent transactions</CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[140px] flex-1 sm:max-w-[200px]">
            <Search
              className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground pointer-events-none"
              aria-hidden
            />
            <Input
              placeholder="Search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-9"
              aria-label="Filter transactions"
            />
          </div>
          <Button variant="outline" size="sm" type="button" className="h-10">
            <Filter />
            Filter
          </Button>
        </div>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <Skeleton className="h-[280px] w-full rounded-md" />
        ) : rows.length === 0 ? (
          <div className="flex h-40 items-center justify-center rounded-md border border-dashed text-sm text-muted-foreground">
            No transactions yet.
          </div>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Description</TableHead>
                <TableHead className="whitespace-nowrap">Date</TableHead>
                <TableHead className="hidden md:table-cell">Method</TableHead>
                <TableHead className="hidden lg:table-cell">Category</TableHead>
                <TableHead>Amount</TableHead>
                <TableHead className="hidden sm:table-cell">Status</TableHead>
                <TableHead className="text-right">Action</TableHead>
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
