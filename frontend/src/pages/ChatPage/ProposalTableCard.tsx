import type { ReactNode } from 'react'
import { useState } from 'react'

import { proposalRowDisplayMeta } from './proposalTableDisplay'
import type { ProposalGroupView, ProposalItemView } from './types'

export interface ProposalTableCardProps {
  group: ProposalGroupView
  messageId: number
  canAct: boolean
  onApproveAll: (messageId: number, groupId: string, version: number) => Promise<void> | void
  onRowDecision?: (messageId: number, proposalId: string, approved: boolean) => Promise<void> | void
  onEditItem?: (
    messageId: number,
    groupId: string,
    itemId: string,
    version: number,
    patch: Record<string, unknown>
  ) => Promise<void> | void
}

const rowStatusLabel = (status: string): string => {
  if (status === 'approved') return 'Approved'
  if (status === 'rejected') return 'Rejected'
  if (status === 'failed') return 'Failed'
  return 'Pending'
}

function buildRowPatch(
  it: ProposalItemView,
  editDesc: string,
  editAmount: string,
  editCurrency: string
): Record<string, unknown> | null {
  const p = it.current_revision.payload
  const prevDesc =
    typeof p.description === 'string' ? p.description : it.current_revision.summary
  const prevAmt = p.amount
  const prevCur = typeof p.currency === 'string' ? p.currency : ''

  const patch: Record<string, unknown> = {}
  if (editDesc.trim() !== prevDesc.trim()) {
    patch.description = editDesc.trim()
  }
  const amtParsed = Number.parseFloat(editAmount.replace(/,/g, ''))
  if (editAmount.trim() !== '' && !Number.isNaN(amtParsed)) {
    if (typeof prevAmt !== 'number' || amtParsed !== prevAmt) {
      patch.amount = amtParsed
    }
  }
  if (editCurrency.trim() !== prevCur) {
    patch.currency = editCurrency.trim() || prevCur || 'HKD'
  }
  return Object.keys(patch).length === 0 ? null : patch
}

interface BatchRowProps {
  it: ProposalItemView
  canAct: boolean
  busyRow: boolean
  savingEdit: boolean
  isEditing: boolean
  editDesc: string
  editAmount: string
  editCurrency: string
  onEditDesc: (v: string) => void
  onEditAmount: (v: string) => void
  onEditCurrency: (v: string) => void
  onStartEdit: (it: ProposalItemView) => void
  onCancelEdit: () => void
  onSaveEdit: (it: ProposalItemView) => void
  onRow: (proposalId: string, approved: boolean) => void
  onEditItem?: ProposalTableCardProps['onEditItem']
}

function legacyOkNoRow(
  legacy: string,
  busyRow: boolean,
  onRow: (proposalId: string, approved: boolean) => void
): ReactNode {
  return (
    <div className="flex flex-wrap gap-1">
      <button
        type="button"
        className="rounded-full border border-zinc-900 px-2 py-0.5 text-[11px] text-zinc-900 disabled:opacity-40"
        disabled={busyRow}
        onClick={() => onRow(legacy, true)}
      >
        OK
      </button>
      <button
        type="button"
        className="rounded-full border border-zinc-300 px-2 py-0.5 text-[11px] text-zinc-600 disabled:opacity-40"
        disabled={busyRow}
        onClick={() => onRow(legacy, false)}
      >
        No
      </button>
    </div>
  )
}

function proposalRowActionCell(props: BatchRowProps): ReactNode {
  const {
    it,
    canAct,
    busyRow,
    savingEdit,
    isEditing,
    onStartEdit,
    onCancelEdit,
    onSaveEdit,
    onRow,
    onEditItem,
  } = props
  const legacy = it.legacy_proposal_id
  const rowPending = it.status === 'pending'

  if (rowPending && canAct && onEditItem) {
    if (isEditing) {
      return (
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            className="rounded-full border border-zinc-900 px-2 py-0.5 text-[11px] text-zinc-900 disabled:opacity-40"
            disabled={busyRow}
            onClick={() => {
              onSaveEdit(it)
            }}
          >
            {savingEdit ? 'Saving…' : 'Save'}
          </button>
          <button
            type="button"
            className="rounded-full border border-zinc-300 px-2 py-0.5 text-[11px] text-zinc-600 disabled:opacity-40"
            disabled={savingEdit}
            onClick={onCancelEdit}
          >
            Cancel
          </button>
        </div>
      )
    }
    return (
      <div className="flex flex-wrap gap-1">
        <button
          type="button"
          className="rounded-full border border-zinc-300 px-2 py-0.5 text-[11px] text-zinc-700 disabled:opacity-40"
          disabled={busyRow}
          onClick={() => onStartEdit(it)}
        >
          Edit
        </button>
        {legacy ? legacyOkNoRow(legacy, busyRow, onRow) : null}
      </div>
    )
  }
  if (legacy && rowPending && canAct) {
    return legacyOkNoRow(legacy, busyRow, onRow)
  }
  return <span className="text-zinc-400">—</span>
}

function CellWithTitle({ text, className }: { text: string; className?: string }) {
  const display = text.trim() || '—'
  return (
    <td
      className={className}
      title={display !== '—' ? display : undefined}
    >
      <span className="line-clamp-2 break-words">{display}</span>
    </td>
  )
}

function ProposalBatchTableRow(props: BatchRowProps) {
  const {
    it,
    savingEdit,
    isEditing,
    editDesc,
    editAmount,
    editCurrency,
    onEditDesc,
    onEditAmount,
    onEditCurrency,
  } = props
  const p = it.current_revision.payload
  const desc =
    typeof p.description === 'string' ? p.description : it.current_revision.summary
  const amount = p.amount
  const currency = typeof p.currency === 'string' ? p.currency : ''
  const amtLabel =
    typeof amount === 'number' ? `${amount.toFixed(2)} ${currency}`.trim() : '—'

  const meta = proposalRowDisplayMeta(it)
  const actions = proposalRowActionCell(props)
  const metaCell = 'px-3 py-2 text-[11px] text-zinc-600 max-w-[min(220px,28vw)]'

  return (
    <tr className="border-b border-zinc-100 last:border-0 align-top">
      <td className="px-3 py-2 text-zinc-900 max-w-[min(200px,24vw)]">
        {isEditing ? (
          <input
            type="text"
            className="w-full min-w-[120px] rounded border border-zinc-300 bg-white px-2 py-1 text-[12px]"
            value={editDesc}
            onChange={(e) => onEditDesc(e.target.value)}
            disabled={savingEdit}
          />
        ) : (
          <span className="line-clamp-2 break-words" title={desc}>
            {desc}
          </span>
        )}
      </td>
      <CellWithTitle text={meta.dateDisplay} className={metaCell} />
      <td className={`${metaCell} text-zinc-800 whitespace-nowrap`}>{meta.typeDisplay}</td>
      <CellWithTitle text={meta.categoryDisplay} className={metaCell} />
      <CellWithTitle text={meta.accountsDisplay} className={metaCell} />
      <CellWithTitle text={meta.tagsDisplay} className={metaCell} />
      <td className="px-3 py-2 tabular-nums text-zinc-800 whitespace-nowrap">
        {isEditing ? (
          <div className="flex flex-wrap items-center gap-1">
            <input
              type="text"
              inputMode="decimal"
              className="w-24 rounded border border-zinc-300 bg-white px-2 py-1 text-[12px] tabular-nums"
              value={editAmount}
              onChange={(e) => onEditAmount(e.target.value)}
              disabled={savingEdit}
            />
            <input
              type="text"
              className="w-14 rounded border border-zinc-300 bg-white px-2 py-1 text-[12px] uppercase"
              value={editCurrency}
              onChange={(e) => onEditCurrency(e.target.value)}
              disabled={savingEdit}
              title="Currency"
            />
          </div>
        ) : (
          amtLabel
        )}
      </td>
      <td className="px-3 py-2 text-zinc-600 whitespace-nowrap">{rowStatusLabel(it.status)}</td>
      <td className="px-3 py-2 w-[200px]">{actions}</td>
    </tr>
  )
}

export const ProposalTableCard = ({
  group,
  messageId,
  canAct,
  onApproveAll,
  onRowDecision,
  onEditItem,
}: ProposalTableCardProps) => {
  const [pendingAll, setPendingAll] = useState(false)
  const [pendingRow, setPendingRow] = useState<string | null>(null)
  const [editingItemId, setEditingItemId] = useState<string | null>(null)
  const [editDesc, setEditDesc] = useState('')
  const [editAmount, setEditAmount] = useState('')
  const [editCurrency, setEditCurrency] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)
  const isGroupPending = group.status === 'pending'
  const hasPendingRows = group.items.some((i) => i.status === 'pending')
  const busyRow = pendingRow !== null || savingEdit

  const handleApproveAll = async () => {
    if (!canAct || !isGroupPending || !hasPendingRows || pendingAll) return
    setPendingAll(true)
    try {
      await onApproveAll(messageId, group.group_id, group.version)
    } finally {
      setPendingAll(false)
    }
  }

  const handleRow = async (proposalId: string, approved: boolean) => {
    if (!onRowDecision || !canAct || busyRow) return
    setPendingRow(proposalId + (approved ? 'y' : 'n'))
    try {
      await onRowDecision(messageId, proposalId, approved)
    } finally {
      setPendingRow(null)
    }
  }

  const startEdit = (it: ProposalItemView) => {
    const p = it.current_revision.payload
    const desc =
      typeof p.description === 'string' ? p.description : it.current_revision.summary
    const amount = p.amount
    setEditingItemId(it.item_id)
    setEditDesc(desc)
    setEditAmount(typeof amount === 'number' ? String(amount) : '')
    setEditCurrency(typeof p.currency === 'string' ? p.currency : '')
  }

  const cancelEdit = () => {
    setEditingItemId(null)
    setEditDesc('')
    setEditAmount('')
    setEditCurrency('')
  }

  const saveEdit = async (it: ProposalItemView) => {
    if (!onEditItem || !canAct || savingEdit) return
    const patch = buildRowPatch(it, editDesc, editAmount, editCurrency)
    if (!patch) {
      cancelEdit()
      return
    }

    setSavingEdit(true)
    try {
      await onEditItem(messageId, group.group_id, it.item_id, group.version, patch)
      cancelEdit()
    } finally {
      setSavingEdit(false)
    }
  }

  return (
    <div className="rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[12px] text-zinc-500">transaction batch</div>
          <div className="mt-1 text-[14px] font-medium text-zinc-900">{group.title}</div>
          {group.summary ? (
            <div className="mt-1 text-[12px] text-zinc-600">{group.summary}</div>
          ) : null}
        </div>
        <div className="rounded-full bg-white px-2.5 py-1 text-[10px] text-zinc-600 border border-zinc-200 shrink-0">
          {group.status}
        </div>
      </div>

      <div className="mt-4 overflow-x-auto border border-zinc-200 rounded-xl bg-white">
        <table className="w-full text-left text-[12px] text-zinc-700">
          <thead>
            <tr className="border-b border-zinc-200 bg-zinc-50/80 text-zinc-500">
              <th className="px-3 py-2 font-medium">Description</th>
              <th className="px-3 py-2 font-medium whitespace-nowrap">Date</th>
              <th className="px-3 py-2 font-medium whitespace-nowrap">Type</th>
              <th className="px-3 py-2 font-medium">Category</th>
              <th className="px-3 py-2 font-medium">Accounts</th>
              <th className="px-3 py-2 font-medium">Tags</th>
              <th className="px-3 py-2 font-medium tabular-nums">Amount</th>
              <th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 font-medium w-[200px]">Actions</th>
            </tr>
          </thead>
          <tbody>
            {[...group.items]
              .sort((a, b) => a.display_order - b.display_order)
              .map((it) => (
                <ProposalBatchTableRow
                  key={it.item_id}
                  it={it}
                  canAct={canAct}
                  busyRow={busyRow}
                  savingEdit={savingEdit}
                  isEditing={editingItemId === it.item_id}
                  editDesc={editDesc}
                  editAmount={editAmount}
                  editCurrency={editCurrency}
                  onEditDesc={setEditDesc}
                  onEditAmount={setEditAmount}
                  onEditCurrency={setEditCurrency}
                  onStartEdit={startEdit}
                  onCancelEdit={cancelEdit}
                  onSaveEdit={(row) => void saveEdit(row)}
                  onRow={(proposalId, approved) => void handleRow(proposalId, approved)}
                  onEditItem={onEditItem}
                />
              ))}
          </tbody>
        </table>
      </div>

      <div className="mt-3 flex items-center gap-2">
        <button
          type="button"
          onClick={() => {
            void handleApproveAll()
          }}
          disabled={!canAct || !isGroupPending || !hasPendingRows || pendingAll}
          className="rounded-full border border-zinc-900 px-3 py-1.5 text-[12px] text-zinc-900 disabled:border-zinc-200 disabled:text-zinc-400"
        >
          {pendingAll ? 'Approving…' : 'Approve all'}
        </button>
        <span className="text-[11px] text-zinc-400">v{group.version}</span>
      </div>
    </div>
  )
}
