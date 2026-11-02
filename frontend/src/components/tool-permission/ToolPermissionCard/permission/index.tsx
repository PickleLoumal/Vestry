import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { useState } from 'react'
import { MessagesPermissionPreview } from './MessagesPermissionPreview'

import { normalizeMemoryMarkdown } from '@/components/memory/memoryMarkdown'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import {
  VESTRY_DECISION_VISIBLE_MS,
  type VestryDecisionOutcome,
  type VestryDecisionPendingAction,
  VestryDecisionPill,
  VestryDecisionRequest,
} from '@/components/ui/VestryDecisionBar'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import { BookOpen02Icon, Tick02Icon, WorkflowCircle06Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { MemoryMarkdownRenderer } from '@/components/memory/MemoryMarkdownRenderer'
import type { ToolPermissionState } from '../../types'
import { MoneyParts } from '@/components/common/MoneyParts'
import { amountNumber, formatCellValue, humanizeKey } from '../shared/formatters'
import { permissionStatusBadgeClass, permissionStatusLabel } from '../shared/statusLabels'
import type { PermissionCardProps } from '../types'

export type CompactDecisionPendingAction = VestryDecisionPendingAction
export type PermissionDecisionOutcome = VestryDecisionOutcome
export const PERMISSION_DECISION_VISIBLE_MS = VESTRY_DECISION_VISIBLE_MS
export const CompactDecisionRequestRow = VestryDecisionRequest
export const PermissionDecisionPill = VestryDecisionPill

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

const textValue = (value: unknown): string | null => {
  if (typeof value !== 'string') {
    return null
  }
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

const hasMemoryUpdateArguments = (args: Record<string, unknown>): boolean =>
  typeof args.memory_type === 'string' &&
  typeof args.title === 'string' &&
  typeof args.body === 'string'

const isRememberPermission = (permission: ToolPermissionState): boolean => {
  const normalizedToolName = permission.toolName.toLowerCase()
  return (
    normalizedToolName === 'remember' ||
    normalizedToolName.includes('remember') ||
    normalizedToolName.includes('memory') ||
    hasMemoryUpdateArguments(permission.arguments ?? {})
  )
}

const isAutomationPermission = (permission: ToolPermissionState): boolean =>
  permission.toolName === 'automation_manage'

const isDreamProfilePermission = (permission: ToolPermissionState): boolean =>
  permission.toolName === 'dream_profile_commit'

const automationActionTitle = (action: unknown) => {
  const value = textValue(action) ?? 'change'
  const labels: Record<string, string> = {
    create: 'Create Automation',
    update: 'Update Automation',
    pause: 'Pause Automation',
    resume: 'Resume Automation',
    run_now: 'Run Automation now',
    delete: 'Delete Automation',
    reset_memory: 'Reset Automation memory',
  }
  return labels[value] ?? 'Change Automation'
}

const automationActionDescription = (action: unknown): string => {
  const value = textValue(action) ?? 'change'
  const descriptions: Record<string, string> = {
    create: 'create an automation',
    update: 'update an automation',
    pause: 'pause an automation',
    resume: 'resume an automation',
    run_now: 'run an automation now',
    delete: 'delete an automation',
    reset_memory: 'reset an automation',
  }
  return descriptions[value] ?? 'change an automation'
}

const formatAutomationTime = (value: unknown, timezone: string) => {
  const raw = textValue(value)
  if (!raw) return null
  const date = new Date(raw)
  return Number.isNaN(date.getTime())
    ? raw
    : `${date.toLocaleString('en-HK', { timeZone: timezone })} · ${raw}`
}

const formatAutomationTrigger = (value: unknown, timezone: string): string | null => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const expression = value as Record<string, unknown>
  const describe = (raw: unknown): string => {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return 'Invalid trigger'
    const node = raw as Record<string, unknown>
    if (node.kind === 'schedule') {
      const schedule = node.schedule as Record<string, unknown> | undefined
      if (schedule?.kind === 'once') {
        return `Once at ${String(schedule.run_at || '—')} · ${timezone}`
      }
      if (schedule?.kind === 'interval') {
        const every = Number(schedule.every || 1)
        const unit = `${String(schedule.unit || 'day')}${every === 1 ? '' : 's'}`
        return `Every ${every} ${unit} at ${String(schedule.local_time || '—')} · ${timezone}`
      }
      return `Cron ${String(schedule?.expression || '—')} · ${timezone}`
    }
    if (node.kind === 'event') {
      const condition = node.condition as Record<string, unknown> | undefined
      const conditionText =
        condition?.op === 'compare'
          ? `${String(condition.field)} ${String(condition.operator)} ${String(condition.value)}`
          : 'matching event conditions'
      return `${String(node.event_type)} · ${conditionText}`
    }
    const children = Array.isArray(node.children) ? node.children : []
    const joiner = node.op === 'and' ? ' AND ' : ' OR '
    const body = children.map(describe).join(joiner)
    return node.window_seconds ? `(${body}) within ${String(node.window_seconds)}s` : `(${body})`
  }
  return describe(expression.root)
}

const AutomationPermissionPreview = ({ permission }: { permission: ToolPermissionState }) => {
  const timezone = getActiveProfileTimezone()
  const args = permission.arguments ?? {}
  const capabilities = Array.isArray(args.enabled_tool_names)
    ? args.enabled_tool_names.filter((value): value is string => typeof value === 'string')
    : []
  const skills = Array.isArray(args.skill_ids)
    ? args.skill_ids.filter((value): value is string => typeof value === 'string')
    : []
  const trigger = formatAutomationTrigger(args.triggers, timezone)
  const grants = capabilities.map((capability) => `${capability} · invoke · current user`)
  const rows = [
    ['Name', args.name],
    ['Automation ID', args.automation_id],
    ['Instruction', args.instruction],
    ['Trigger', trigger],
    ['First run', formatAutomationTime(args.first_run_at, timezone)],
    ['Model', [args.provider, args.model].filter(Boolean).join(' · ') || null],
    ['Skills', skills.length ? skills.join(', ') : null],
    ['Capabilities', capabilities.length ? capabilities.join(', ') : null],
    ['Grants', grants.length ? grants.join('\n') : null],
    [
      'Web search',
      typeof args.web_search === 'boolean' ? (args.web_search ? 'Enabled' : 'Disabled') : null,
    ],
    ['Authorization', args.authorization_scope],
  ].filter(
    (row): row is [string, unknown] => row[1] !== null && row[1] !== undefined && row[1] !== ''
  )

  return (
    <div className="px-5 py-4">
      <dl className="divide-y divide-border-soft rounded-xl border border-border-soft bg-background">
        {rows.map(([label, value]) => (
          <div
            key={label}
            className="grid gap-1 px-4 py-3 sm:grid-cols-[9rem_minmax(0,1fr)] sm:gap-4"
          >
            <dt className="text-[12px] font-medium text-muted-foreground">{label}</dt>
            <dd className="min-w-0 whitespace-pre-wrap break-words text-[13px] leading-5 text-foreground">
              {String(value)}
            </dd>
          </div>
        ))}
      </dl>
      {args.action === 'delete' ? (
        <p className="mt-3 rounded-lg bg-red-soft px-3 py-2 text-[11px] leading-4 text-red-ink">
          The definition will be deleted. Its memory.md will be archived locally and existing Chats
          will remain.
        </p>
      ) : capabilities.length > 0 ? (
        <p className="mt-3 rounded-lg bg-amber-soft px-3 py-2 text-[11px] leading-4 text-amber-ink">
          Capabilities that require interaction may pause an attempt until you authorize them in
          Chat.
        </p>
      ) : null}
    </div>
  )
}

const RememberPermissionPreview = ({ permission }: { permission: ToolPermissionState }) => {
  const args = permission.arguments ?? {}
  const body = textValue(args.body)

  if (!body) return null

  return (
    <div className="px-6 pb-6 pt-0">
      <MemoryMarkdownRenderer className="prose-sm text-[13px] leading-6 text-strong prose-p:my-0 prose-p:leading-6 prose-strong:font-semibold prose-strong:text-foreground prose-ul:my-2 prose-ol:my-2 prose-li:my-0">
        {normalizeMemoryMarkdown(body)}
      </MemoryMarkdownRenderer>
    </div>
  )
}

const GenericPermissionPreview = ({
  argumentEntries,
  hasTotal,
  amountRaw,
  currencyRaw,
}: {
  argumentEntries: [string, unknown][]
  hasTotal: boolean
  amountRaw: unknown
  currencyRaw: unknown
}) => (
  <div className="flex flex-col gap-0 px-5 py-4">
    {argumentEntries.length === 0 ? (
      <div className="rounded-xl border border-border-soft bg-surface-soft px-4 py-6 text-center text-sm text-muted-foreground">
        No parameters on this request.
      </div>
    ) : (
      <dl className="divide-y divide-border-soft rounded-xl border border-border-soft bg-background">
        {argumentEntries.map(([key, value]) => (
          <div
            key={key}
            className="grid gap-1 px-4 py-3 sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-4"
          >
            <dt className="text-[12px] font-medium text-muted-foreground">{humanizeKey(key)}</dt>
            <dd
              className={cn(
                'min-w-0 whitespace-pre-wrap break-words text-[13px] leading-5 text-foreground',
                (key === 'amount' || key.endsWith('_amount')) && 'tabular-nums'
              )}
            >
              {formatCellValue(key, value)}
            </dd>
          </div>
        ))}
        {hasTotal ? (
          <div className="grid gap-1 border-t border-border bg-surface-soft/70 px-4 py-3 sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-4">
            <dt className="text-[12px] font-semibold text-strong">Total</dt>
            <dd className="text-[13px] font-semibold tabular-nums text-foreground">
              <MoneyParts
                amount={amountRaw as number | string}
                currency={String(currencyRaw).trim()}
                options={currencyMoneyOptions(String(currencyRaw).trim())}
                className="inline-block text-right"
              />
            </dd>
          </div>
        ) : null}
      </dl>
    )}
  </div>
)

const PermissionHeader = ({
  isRemember,
  title,
  status,
}: {
  isRemember: boolean
  title: string
  status: ToolPermissionState['status']
}) => (
  <CardHeader
    className={cn(
      'flex flex-col gap-3 space-y-0 bg-background sm:flex-row sm:items-start sm:justify-between',
      isRemember ? 'px-6 pb-4 pt-6' : 'border-b border-border-soft px-5 py-4'
    )}
  >
    <div className="flex min-w-0 flex-col gap-1">
      {!isRemember ? (
        <p className="text-[10px] font-medium uppercase tracking-[0.12em] text-subtle">
          Tool permission
        </p>
      ) : null}
      <CardTitle className="text-base font-semibold leading-snug tracking-tight text-foreground">
        {title}
      </CardTitle>
    </div>
    {isRemember && status === 'allowed' ? (
      <div className="inline-flex shrink-0 items-center gap-1.5 text-[12px] font-medium leading-none text-emerald-ink">
        <span className="inline-flex size-3.5 items-center justify-center rounded-full bg-emerald-600 text-white">
          <HugeiconsIcon icon={Tick02Icon} size={10} strokeWidth={3} aria-hidden />
        </span>
        <span>Memorised</span>
      </div>
    ) : (
      <Badge
        variant="outline"
        className={cn('shrink-0 text-[11px] font-medium', permissionStatusBadgeClass(status))}
      >
        {permissionStatusLabel(status)}
      </Badge>
    )}
  </CardHeader>
)

const PermissionFooter = ({
  isRemember,
  pendingAction,
  onDecision,
}: {
  isRemember: boolean
  pendingAction: CompactDecisionPendingAction
  onDecision: (approved: boolean) => void
}) => (
  <CardFooter
    className={cn(
      'flex flex-col gap-3 bg-background px-5 py-4 sm:flex-row sm:items-center sm:justify-end',
      !isRemember && 'border-t border-border-soft'
    )}
  >
    <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center sm:justify-end">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="w-full sm:w-auto"
        disabled={pendingAction !== null}
        aria-busy={pendingAction === 'reject'}
        onClick={() => {
          onDecision(false)
        }}
      >
        Decline
      </Button>
      <Button
        type="button"
        variant="default"
        size="sm"
        className="w-full sm:w-auto"
        disabled={pendingAction !== null}
        aria-busy={pendingAction === 'approve'}
        onClick={() => {
          onDecision(true)
        }}
      >
        Authorize
      </Button>
    </div>
  </CardFooter>
)

export const PermissionRequestCard = ({ permission, onDecision }: PermissionCardProps) => {
  const argumentEntries = displayArgumentEntries(permission)
  const [pendingAction, setPendingAction] = useState<CompactDecisionPendingAction>(null)
  const isPending = permission.status === 'pending'
  const isRemember = isRememberPermission(permission)
  const isAutomation = isAutomationPermission(permission)
  const isDreamProfile = isDreamProfilePermission(permission)
  const args = permission.arguments ?? {}
  const headerTitle = isRemember
    ? (textValue(args.title) ?? 'Memory update')
    : isAutomation
      ? automationActionTitle(args.action)
      : 'Authorization request'
  const shouldShowReason = Boolean(
    permission.reason && permission.status !== 'allowed' && !isRemember
  )
  const shouldShowMatchedRule = Boolean(permission.matchedRule && !isRemember)

  const amountRaw = args.amount
  const currencyRaw = args.currency
  const hasTotal =
    amountNumber(amountRaw) !== null &&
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

  if (permission.toolName.startsWith('messages_')) {
    return <MessagesPermissionPreview key={permission.callId} permission={permission} onDecision={onDecision} />
  }

  if (isDreamProfile && isPending && onDecision) {
    return (
      <VestryDecisionRequest
        icon={BookOpen02Icon}
        iconLabel="Dream"
        message="Vestry Agent would like to update your personal profile."
        pendingAction={pendingAction}
        onDecision={(approved) => {
          void handleDecision(approved)
        }}
      />
    )
  }

  if (isRemember && isPending && onDecision) {
    return (
      <VestryDecisionRequest
        icon={BookOpen02Icon}
        iconLabel="Memory"
        message="Vestry Agent would like to update your memory."
        pendingAction={pendingAction}
        onDecision={(approved) => {
          void handleDecision(approved)
        }}
      />
    )
  }

  if (isAutomation && isPending && onDecision) {
    return (
      <VestryDecisionRequest
        icon={WorkflowCircle06Icon}
        iconLabel="Automation"
        message={`Vestry would like to ${automationActionDescription(args.action)}.`}
        secondaryText={textValue(args.name)}
        pendingAction={pendingAction}
        onDecision={(approved) => {
          void handleDecision(approved)
        }}
      />
    )
  }

  if ((isRemember || isAutomation) && !isPending) {
    return null
  }

  return (
    <Card className="w-full overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_10px_24px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]">
      <PermissionHeader isRemember={isRemember} title={headerTitle} status={permission.status} />

      <CardContent className="p-0">
        {shouldShowReason ? (
          <div className="border-b border-border-soft px-5 py-3">
            <p className="text-[11px] font-medium text-muted-foreground">Review note</p>
            <p className="mt-1 text-[13px] leading-relaxed text-strong">{permission.reason}</p>
          </div>
        ) : null}

        {isRemember ? (
          <RememberPermissionPreview permission={permission} />
        ) : isAutomation ? (
          <AutomationPermissionPreview permission={permission} />
        ) : (
          <GenericPermissionPreview
            argumentEntries={argumentEntries}
            hasTotal={hasTotal}
            amountRaw={amountRaw}
            currencyRaw={currencyRaw}
          />
        )}

        {shouldShowMatchedRule ? (
          <>
            <Separator className="bg-muted" />
            <p className="px-5 py-3 text-[11px] leading-relaxed text-muted-foreground">
              Policy match · {permission.matchedRule}
            </p>
          </>
        ) : null}
      </CardContent>

      {isPending && onDecision ? (
        <PermissionFooter
          isRemember={isRemember}
          pendingAction={pendingAction}
          onDecision={(approved) => {
            void handleDecision(approved)
          }}
        />
      ) : null}
    </Card>
  )
}
