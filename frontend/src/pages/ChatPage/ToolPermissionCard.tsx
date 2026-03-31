import { useState } from 'react'
import type { ToolPermissionState } from './types'

interface ToolPermissionCardProps {
  permission: ToolPermissionState
  onDecision?: (callId: string, approved: boolean) => Promise<void> | void
}

const statusLabel = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      return 'Pending'
    case 'denied':
      return 'Denied'
    case 'passthrough':
      return 'Bypassed'
    case 'allowed':
      return 'Allowed'
  }
}

const statusTone = (status: ToolPermissionState['status']): string => {
  switch (status) {
    case 'pending':
      return 'bg-amber-50 text-amber-700 border-amber-200'
    case 'denied':
      return 'bg-rose-50 text-rose-700 border-rose-200'
    case 'passthrough':
      return 'bg-zinc-100 text-zinc-700 border-zinc-200'
    case 'allowed':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200'
  }
}

export const ToolPermissionCard = ({ permission, onDecision }: ToolPermissionCardProps) => {
  const argumentEntries = Object.entries(permission.arguments ?? {})
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const isPending = permission.status === 'pending'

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
    <div className="rounded-2xl border border-zinc-200 bg-white px-4 py-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[12px] text-zinc-500">Tool permission</div>
          <div className="mt-1 text-[14px] font-medium text-zinc-900">{permission.toolName}</div>
        </div>
        <span
          className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusTone(permission.status)}`}
        >
          {statusLabel(permission.status)}
        </span>
      </div>

      {permission.reason ? (
        <p className="mt-3 text-[13px] leading-6 text-zinc-600">{permission.reason}</p>
      ) : null}

      {argumentEntries.length > 0 ? (
        <div className="mt-3 space-y-1 text-[12px] text-zinc-500">
          {argumentEntries.map(([key, value]) => (
            <div key={key} className="flex items-start gap-2">
              <span className="min-w-0 shrink-0 font-medium text-zinc-500">{key}</span>
              <span className="min-w-0 break-all text-zinc-700">{String(value)}</span>
            </div>
          ))}
        </div>
      ) : null}

      {permission.matchedRule ? (
        <div className="mt-3 text-[11px] text-zinc-400">Rule: {permission.matchedRule}</div>
      ) : null}

      {isPending && onDecision ? (
        <div className="mt-4 flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              void handleDecision(true)
            }}
            disabled={pendingAction !== null}
            className="rounded-full border border-zinc-200 px-3 py-1.5 text-[12px] text-zinc-900 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {pendingAction === 'approve' ? 'Allowing...' : 'Allow'}
          </button>
          <button
            type="button"
            onClick={() => {
              void handleDecision(false)
            }}
            disabled={pendingAction !== null}
            className="rounded-full border border-zinc-200 px-3 py-1.5 text-[12px] text-zinc-600 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {pendingAction === 'reject' ? 'Denying...' : 'Deny'}
          </button>
        </div>
      ) : null}
    </div>
  )
}
