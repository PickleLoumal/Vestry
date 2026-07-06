import { useState } from 'react'

import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { ToolPermissionState } from '../../types'
import { MoneyParts } from '../shared/MoneyParts'
import { formatCellValue, humanizeKey } from '../shared/formatters'
import { permissionStatusBadgeClass, permissionStatusLabel } from '../shared/statusLabels'
import type { PermissionCardProps } from '../types'

const PERMISSION_FIELD_ORDER = [
  'type',
  'amount',
  'currency',
  'description',
  'date',
  'source_account_id',
  'destination_account_id',
  'category_id',
  'tags',
] as const

const sortArgumentEntries = (entries: [string, unknown][]): [string, unknown][] => {
  const weight = new Map<string, number>(PERMISSION_FIELD_ORDER.map((key, index) => [key, index]))
  return [...entries].sort((a, b) => {
    const wa = weight.get(a[0]) ?? PERMISSION_FIELD_ORDER.length
    const wb = weight.get(b[0]) ?? PERMISSION_FIELD_ORDER.length
    if (wa !== wb) {
      return wa - wb
    }
    return a[0].localeCompare(b[0])
  })
}

const displayArgumentEntries = (permission: ToolPermissionState): [string, unknown][] => {
  const raw = permission.arguments ?? {}
  let merged: Record<string, unknown> = { ...raw }
  if (
    permission.toolName === 'propose_transaction' &&
    !Object.prototype.hasOwnProperty.call(merged, 'tags')
  ) {
    merged = { ...merged, tags: null }
  }
  return sortArgumentEntries(Object.entries(merged))
}

export const PermissionRequestCard = ({ permission, onDecision }: PermissionCardProps) => {
  const argumentEntries = displayArgumentEntries(permission)
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const isPending = permission.status === 'pending'

  const args = permission.arguments ?? {}
  const amountRaw = args.amount
  const currencyRaw = args.currency
  const hasTotal =
    typeof amountRaw === 'number' &&
    typeof currencyRaw === 'string' &&
    currencyRaw.trim().length > 0

  const handleDecision = async (approved: boolean) => {
    if (!onDecision) {
      return
    }
    setPendingAction(approved ? 'approve' : 'reject')
    try {
      await onDecision(permission.callId, approved)
    } finally {
      setPendingAction(null)
    }
  }

  return (
    <Card className="overflow-hidden rounded-xl border-border shadow-sm">
      <CardHeader className="flex flex-col gap-3 space-y-0 border-b border-border bg-muted/25 p-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <CardTitle className="text-base font-semibold leading-snug tracking-tight text-foreground">
            Authorization request
          </CardTitle>
        </div>
        <Badge
          variant="outline"
          className={cn(
            'shrink-0 text-[11px] font-medium',
            permissionStatusBadgeClass(permission.status)
          )}
        >
          {permissionStatusLabel(permission.status)}
        </Badge>
      </CardHeader>

      <CardContent className="p-0">
        {permission.reason ? (
          <div className="border-b border-border px-5 py-4">
            <p className="text-[11px] font-medium text-muted-foreground">Notes</p>
            <p className="mt-1 text-sm leading-relaxed text-foreground">{permission.reason}</p>
          </div>
        ) : null}

        <Table>
          <TableHeader>
            <TableRow className="border-border hover:bg-transparent">
              <TableHead className="h-9 w-[38%] px-5 py-2 text-xs font-medium text-muted-foreground">
                Field
              </TableHead>
              <TableHead className="h-9 px-5 py-2 text-xs font-medium text-muted-foreground">
                Value
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {argumentEntries.length === 0 ? (
              <TableRow className="border-border hover:bg-transparent">
                <TableCell
                  colSpan={2}
                  className="px-5 py-6 text-center text-sm text-muted-foreground"
                >
                  No parameters on this request.
                </TableCell>
              </TableRow>
            ) : (
              argumentEntries.map(([key, value]) => (
                <TableRow key={key} className="border-border">
                  <TableCell className="px-5 py-2.5 align-top text-xs font-medium text-muted-foreground">
                    {humanizeKey(key)}
                  </TableCell>
                  <TableCell
                    className={cn(
                      'max-w-[min(28rem,55vw)] px-5 py-2.5 text-sm break-words text-foreground',
                      (key === 'amount' || key.endsWith('_amount')) && 'tabular-nums'
                    )}
                  >
                    {formatCellValue(key, value)}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
          {hasTotal ? (
            <tfoot>
              <TableRow className="border-t-2 border-border bg-muted/20 hover:bg-muted/20">
                <TableHead
                  scope="row"
                  className="h-11 px-5 py-3 text-left text-xs font-semibold text-foreground"
                >
                  Total
                </TableHead>
                <TableCell className="px-5 py-3 text-sm font-semibold tabular-nums text-foreground">
                  <MoneyParts
                    amount={amountRaw}
                    currency={String(currencyRaw).trim()}
                    className="inline-block text-right"
                  />
                </TableCell>
              </TableRow>
            </tfoot>
          ) : null}
        </Table>

        {permission.matchedRule ? (
          <>
            <Separator />
            <p className="px-5 py-3 text-[11px] leading-relaxed text-muted-foreground">
              Policy match · {permission.matchedRule}
            </p>
          </>
        ) : null}
      </CardContent>

      {isPending && onDecision ? (
        <CardFooter className="flex flex-col gap-3 border-t border-border bg-muted/10 p-5 sm:flex-row sm:items-center sm:justify-end">
          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="w-full sm:w-auto"
              disabled={pendingAction !== null}
              aria-busy={pendingAction === 'reject'}
              onClick={() => {
                void handleDecision(false)
              }}
            >
              {pendingAction === 'reject' ? 'Declining…' : 'Decline'}
            </Button>
            <Button
              type="button"
              variant="default"
              size="sm"
              className="w-full sm:w-auto"
              disabled={pendingAction !== null}
              aria-busy={pendingAction === 'approve'}
              onClick={() => {
                void handleDecision(true)
              }}
            >
              {pendingAction === 'approve' ? 'Authorizing…' : 'Authorize'}
            </Button>
          </div>
        </CardFooter>
      ) : null}
    </Card>
  )
}
