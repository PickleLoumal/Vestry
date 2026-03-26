import { useState } from 'react'

import type { ApprovalRequest } from './types'

interface ApprovalCardProps {
  approval: ApprovalRequest
  onDecision?: (proposalId: string, approved: boolean) => Promise<void> | void
}

const statusLabel = (status: ApprovalRequest['status']): string => {
  if (status === 'approved') return 'Approved'
  if (status === 'rejected') return 'Rejected'
  return 'Pending'
}

export const ApprovalCard = ({ approval, onDecision }: ApprovalCardProps) => {
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const isPending = (approval.status ?? 'pending') === 'pending'

  const handleDecision = async (approved: boolean) => {
    if (!onDecision || !isPending) return
    setPendingAction(approved ? 'approve' : 'reject')
    try {
      await onDecision(approval.proposal_id, approved)
    } finally {
      setPendingAction(null)
    }
  }

  return (
    <div className="rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <div className="text-[12px] text-zinc-500">{approval.action_type}</div>
          <div className="mt-1 text-[14px] font-medium text-zinc-900">{approval.summary}</div>
        </div>
        <div className="rounded-full bg-white px-2.5 py-1 text-[10px] text-zinc-600 border border-zinc-200">
          {statusLabel(approval.status)}
        </div>
      </div>

      {Object.keys(approval.details ?? {}).length > 0 && (
        <div className="mt-3 space-y-1 text-[12px] text-zinc-600">
          {Object.entries(approval.details).map(([key, value]) => (
            <div key={key} className="flex items-center justify-between gap-3">
              <span className="text-zinc-500">{key}</span>
              <span className="text-zinc-800">{String(value)}</span>
            </div>
          ))}
        </div>
      )}

      {approval.impact && Object.keys(approval.impact).length > 0 && (
        <div className="mt-3 rounded-xl bg-white px-3 py-2 text-[12px] text-zinc-600 border border-zinc-200">
          {Object.entries(approval.impact).map(([key, value]) => (
            <div key={key} className="flex items-center justify-between gap-3">
              <span className="text-zinc-500">{key}</span>
              <span className="text-zinc-800">{String(value)}</span>
            </div>
          ))}
        </div>
      )}

      <div className="mt-3 flex items-center gap-2">
        <button
          type="button"
          onClick={() => {
            void handleDecision(true)
          }}
          disabled={!isPending || pendingAction !== null}
          className="rounded-full border border-zinc-900 px-3 py-1.5 text-[12px] text-zinc-900 disabled:border-zinc-200 disabled:text-zinc-400"
        >
          {pendingAction === 'approve' ? 'Approving...' : 'Approve'}
        </button>
        <button
          type="button"
          onClick={() => {
            void handleDecision(false)
          }}
          disabled={!isPending || pendingAction !== null}
          className="rounded-full border border-zinc-300 px-3 py-1.5 text-[12px] text-zinc-600 disabled:text-zinc-400"
        >
          {pendingAction === 'reject' ? 'Rejecting...' : 'Reject'}
        </button>
      </div>
    </div>
  )
}
