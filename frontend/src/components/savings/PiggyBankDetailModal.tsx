import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Calendar,
  Edit3,
  FileText,
  Target,
  Trash2,
  TrendingDown,
  TrendingUp,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useDeletePiggyBank, usePiggyBankEvents, useUpdatePiggyBank } from './api'
import {
  accountIdsReservedByOtherGoals,
  piggyFundingAccountsLabel,
  piggyLedgerInclusionInitial,
  type PiggyBank,
  type PiggyBankEvent,
  type PiggyBankUpdateRequest,
} from './types'

interface PiggyBankDetailModalProps {
  piggyBank: PiggyBank
  onClose: () => void
  allPiggyBanks: PiggyBank[]
}

export function PiggyBankDetailModal({ piggyBank, onClose, allPiggyBanks }: PiggyBankDetailModalProps) {
  const [isEditing, setIsEditing] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  // Edit form state
  const [editName, setEditName] = useState(piggyBank.name)
  const [editTargetAmount, setEditTargetAmount] = useState(
    piggyBank.target_amount?.toString() || ''
  )
  const [editTargetDate, setEditTargetDate] = useState(piggyBank.target_date || '')
  const [editNotes, setEditNotes] = useState(piggyBank.notes || '')
  const [editAccountIds, setEditAccountIds] = useState<Set<string>>(() => new Set())
  const [editCountLedgerBalanceIds, setEditCountLedgerBalanceIds] = useState<Set<string>>(
    () => new Set()
  )
  const prevEditSelCountRef = useRef<number | null>(null)
  const [accountEditError, setAccountEditError] = useState<string | null>(null)

  const { data: accountsData } = useAccountsForType('transfer')
  const fundingAccounts = accountsData?.source_accounts ?? []

  const reservedByGoal = useMemo(
    () => accountIdsReservedByOtherGoals(allPiggyBanks, piggyBank.id),
    [allPiggyBanks, piggyBank.id]
  )

  const { data: eventsData, isLoading: eventsLoading } = usePiggyBankEvents(piggyBank.id)
  const updatePiggyBank = useUpdatePiggyBank()
  const deletePiggyBank = useDeletePiggyBank()

  const events = eventsData?.events || []
  const percentage = piggyBank.percentage || 0

  const fundingIdsUnchanged = useMemo(() => {
    const orig =
      piggyBank.linked_accounts?.map((a) => a.id) ??
      (piggyBank.account_id ? [piggyBank.account_id] : [])
    const o = new Set(orig)
    if (o.size !== editAccountIds.size) return false
    return orig.every((id) => editAccountIds.has(id))
  }, [piggyBank, editAccountIds])

  const inclusionUnchanged = useMemo(() => {
    if (!fundingIdsUnchanged) return false
    const origInc = piggyLedgerInclusionInitial(piggyBank)
    if (origInc.size !== editCountLedgerBalanceIds.size) return false
    for (const id of origInc) {
      if (!editCountLedgerBalanceIds.has(id)) return false
    }
    return true
  }, [fundingIdsUnchanged, piggyBank, editCountLedgerBalanceIds])

  useEffect(() => {
    if (!isEditing) {
      prevEditSelCountRef.current = null
      return
    }
    const n = editAccountIds.size
    const prev = prevEditSelCountRef.current
    if (prev === null) {
      prevEditSelCountRef.current = n
      return
    }
    prevEditSelCountRef.current = n

    if (n === 0) {
      setEditCountLedgerBalanceIds(new Set())
      return
    }
    if (prev === 1 && n >= 2) {
      setEditCountLedgerBalanceIds(new Set())
      return
    }
    setEditCountLedgerBalanceIds((prevSet) => new Set([...prevSet].filter((id) => editAccountIds.has(id))))
  }, [isEditing, editAccountIds])

  const toggleEditAccount = (id: string) => {
    setAccountEditError(null)
    setEditAccountIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleEditCountLedgerBalance = (id: string) => {
    setEditCountLedgerBalanceIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const handleSave = async () => {
    if (editAccountIds.size === 0) {
      setAccountEditError('Select at least one funding account.')
      return
    }
    const picked = fundingAccounts.filter((a) => editAccountIds.has(a.id))
    const curs = new Set(picked.map((a) => a.currency_code))
    if (curs.size > 1) {
      setAccountEditError('Linked accounts must use the same currency.')
      return
    }
    try {
      const payload: PiggyBankUpdateRequest & { id: string } = {
        id: piggyBank.id,
        name: editName !== piggyBank.name ? editName : undefined,
        target_amount: editTargetAmount ? Number.parseFloat(editTargetAmount) : undefined,
        target_date: editTargetDate || undefined,
        notes: editNotes || undefined,
      }
      if (!fundingIdsUnchanged) {
        payload.account_ids = Array.from(editAccountIds)
        payload.include_ledger_balance_by_account_id = Object.fromEntries(
          [...editAccountIds].map((id) => [id, editCountLedgerBalanceIds.has(id)])
        )
      } else if (!inclusionUnchanged) {
        payload.include_ledger_balance_by_account_id = Object.fromEntries(
          [...editAccountIds].map((id) => [id, editCountLedgerBalanceIds.has(id)])
        )
      }
      await updatePiggyBank.mutateAsync(payload)
      setIsEditing(false)
    } catch (error) {
      console.error('Failed to update piggy bank:', error)
    }
  }

  const handleDelete = async () => {
    try {
      await deletePiggyBank.mutateAsync(piggyBank.id)
      onClose()
    } catch (error) {
      console.error('Failed to delete piggy bank:', error)
    }
  }

  const formatDate = (dateStr: string) => {
    return new Date(dateStr).toLocaleDateString('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
    })
  }

  return (
    <>
      {/* Backdrop */}
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        onClick={onClose}
        className="fixed inset-0 bg-white/80 backdrop-blur-sm z-40"
      />

      {/* Modal */}
      <motion.div
        initial={{ opacity: 0, scale: 0.95, y: 20 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.95, y: 20 }}
        transition={{ type: 'spring', damping: 25, stiffness: 300 }}
        className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-3xl bg-white shadow-2xl z-50 rounded-2xl border border-zinc-100 max-h-[90vh] overflow-hidden flex flex-col"
      >
        {/* Header */}
        <div className="p-8 pb-0 flex justify-between items-start">
          <div className="flex-1">
            {isEditing ? (
              <input
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                className="text-2xl font-light tracking-tight text-zinc-900 bg-transparent border-b border-zinc-200 focus:border-zinc-900 focus:outline-none w-full pb-1"
              />
            ) : (
              <h2 className="text-2xl font-light tracking-tight text-zinc-900">{piggyBank.name}</h2>
            )}
            <div className="mt-2 text-zinc-400 text-[10px] font-mono tracking-wide">
              {piggyFundingAccountsLabel(piggyBank)}
            </div>
            {!isEditing ? (
              <p className="mt-2 text-xs text-zinc-500 font-light leading-relaxed">
                {(() => {
                  const rows = piggyBank.linked_accounts?.length
                    ? piggyBank.linked_accounts
                    : piggyBank.account_id
                      ? [{ id: piggyBank.account_id, name: piggyBank.account_name }]
                      : []
                  if (rows.length === 0) return null
                  const withBal = rows.filter((r) => r.include_ledger_balance === true)
                  if (withBal.length === 0) {
                    return 'Progress uses only the savings goal balance (not linked account balances).'
                  }
                  if (withBal.length === rows.length) {
                    return 'Progress includes ledger balance from all linked accounts.'
                  }
                  return `Ledger balance included from: ${withBal.map((r) => r.name).join(' · ')}`
                })()}
              </p>
            ) : null}
          </div>

          <div className="flex items-center gap-2">
            {!isEditing && (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => {
                    const ids =
                      piggyBank.linked_accounts?.map((a) => a.id) ??
                      (piggyBank.account_id ? [piggyBank.account_id] : [])
                    setEditAccountIds(new Set(ids))
                    setEditCountLedgerBalanceIds(piggyLedgerInclusionInitial(piggyBank))
                    setAccountEditError(null)
                    setIsEditing(true)
                  }}
                  className="text-zinc-400 hover:text-zinc-900"
                  aria-label="Edit savings goal"
                >
                  <Edit3 className="h-5 w-5" />
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setShowDeleteConfirm(true)}
                  className="text-zinc-400 hover:text-red-600"
                  aria-label="Delete savings goal"
                >
                  <Trash2 className="h-5 w-5" />
                </Button>
              </>
            )}
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={onClose}
              className="text-zinc-400 hover:text-zinc-900"
              aria-label="Close"
            >
              <X className="h-5 w-5" />
            </Button>
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-8 pt-6">
          {/* Progress Section */}
          <div className="mb-8">
            <div className="flex items-baseline gap-2 mb-4">
              <span className="text-[10px] font-mono text-zinc-400 tracking-tight">
                {piggyBank.currency_code === 'HKD' ? 'HK$' : piggyBank.currency_code}
              </span>
              <span className="text-5xl font-light tracking-tighter text-zinc-900">
                {piggyBank.current_amount.toLocaleString()}
              </span>
              {piggyBank.target_amount && (
                <span className="text-zinc-300 text-2xl font-light tracking-tight">
                  / {piggyBank.target_amount.toLocaleString()}
                </span>
              )}
            </div>

            {/* Progress Bar */}
            {piggyBank.target_amount && (
              <div className="relative h-2 bg-zinc-100 rounded-full overflow-hidden">
                <motion.div
                  initial={{ width: 0 }}
                  animate={{ width: `${Math.min(percentage, 100)}%` }}
                  transition={{ duration: 1, ease: 'easeOut' }}
                  className={cn(
                    'absolute inset-y-0 left-0 rounded-full',
                    percentage >= 100 ? 'bg-emerald-500' : 'bg-zinc-900'
                  )}
                />
              </div>
            )}

            <div className="flex items-center justify-between mt-3 text-[10px] font-mono tracking-wide text-zinc-400">
              <span>{percentage.toFixed(1)}% complete</span>
              {piggyBank.left_to_save && piggyBank.left_to_save > 0 && (
                <span>
                  {piggyBank.currency_code === 'HKD' ? 'HK$' : piggyBank.currency_code}{' '}
                  {piggyBank.left_to_save.toLocaleString()} left
                </span>
              )}
            </div>
          </div>

          {/* Details Grid */}
          <div className="grid grid-cols-2 gap-6 mb-8 pb-8 border-b border-zinc-100">
            <div>
              <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                <Calendar className="w-3 h-3" />
                <span>Start Date</span>
              </div>
              {isEditing ? (
                <span className="text-lg font-light tracking-tight text-zinc-900">
                  {piggyBank.start_date ? formatDate(piggyBank.start_date) : '—'}
                </span>
              ) : (
                <span className="text-lg font-light tracking-tight text-zinc-900">
                  {piggyBank.start_date ? formatDate(piggyBank.start_date) : '—'}
                </span>
              )}
            </div>

            <div>
              <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                <Target className="w-3 h-3" />
                <span>Target Date</span>
              </div>
              {isEditing ? (
                <input
                  type="date"
                  value={editTargetDate}
                  onChange={(e) => setEditTargetDate(e.target.value)}
                  className="text-lg font-light tracking-tight text-zinc-900 bg-transparent border-b border-zinc-200 focus:border-zinc-900 focus:outline-none"
                />
              ) : (
                <span className="text-lg font-light tracking-tight text-zinc-900">
                  {piggyBank.target_date ? formatDate(piggyBank.target_date) : '—'}
                </span>
              )}
            </div>

            {isEditing && (
              <>
                <div className="col-span-2">
                  <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                    <FileText className="w-3 h-3" />
                    <span>Linked accounts</span>
                  </div>
                  <p className="text-xs text-zinc-500 font-light mb-2">
                    Optional: per account, include ledger balance in progress (off by default).
                  </p>
                  <div className="max-h-40 overflow-y-auto space-y-2 rounded-md border border-zinc-100 p-2">
                    {fundingAccounts.map((acc) => {
                      const checked = editAccountIds.has(acc.id)
                      const takenBy = reservedByGoal.get(acc.id)
                      const rowLocked = Boolean(takenBy) && !checked
                      return (
                        <div
                          key={acc.id}
                          className={cn(
                            'rounded px-1 py-1.5 text-sm font-light',
                            rowLocked ? 'opacity-50' : '',
                            checked ? 'bg-zinc-50' : 'hover:bg-zinc-50/80'
                          )}
                        >
                          <label
                            className={cn(
                              'flex items-center gap-2',
                              rowLocked ? 'cursor-not-allowed' : 'cursor-pointer'
                            )}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={rowLocked}
                              onChange={() => toggleEditAccount(acc.id)}
                              className="h-3.5 w-3.5 rounded border-zinc-300"
                            />
                            <span className="text-zinc-800">
                              {acc.name}{' '}
                              <span className="text-zinc-400">
                                ({acc.currency_code === 'HKD' ? 'HK$' : acc.currency_code})
                              </span>
                              {takenBy ? (
                                <span className="block text-xs text-zinc-400 font-light mt-0.5">
                                  In use by «{takenBy}»
                                </span>
                              ) : null}
                            </span>
                          </label>
                          {checked ? (
                            <label className="mt-1.5 ml-6 flex cursor-pointer items-center gap-2 text-xs text-zinc-600">
                              <input
                                type="checkbox"
                                checked={editCountLedgerBalanceIds.has(acc.id)}
                                onChange={() => toggleEditCountLedgerBalance(acc.id)}
                                className="h-3 w-3 rounded border-zinc-300"
                              />
                              <span>Include current balance in goal progress</span>
                            </label>
                          ) : null}
                        </div>
                      )
                    })}
                  </div>
                  {accountEditError ? (
                    <p className="mt-1 text-xs text-red-600 font-light">{accountEditError}</p>
                  ) : null}
                </div>
                <div>
                  <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                    <Target className="w-3 h-3" />
                    <span>Target Amount</span>
                  </div>
                  <input
                    type="text"
                    inputMode="decimal"
                    value={editTargetAmount}
                    onChange={(e) => setEditTargetAmount(e.target.value.replace(/[^0-9.]/g, ''))}
                    placeholder="0"
                    className="text-lg font-light tracking-tight text-zinc-900 bg-transparent border-b border-zinc-200 focus:border-zinc-900 focus:outline-none w-full"
                  />
                </div>

                <div className="col-span-2">
                  <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                    <FileText className="w-3 h-3" />
                    <span>Notes</span>
                  </div>
                  <textarea
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    placeholder="Add notes..."
                    rows={2}
                    className="w-full text-base font-light tracking-tight text-zinc-900 bg-transparent border-b border-zinc-200 focus:border-zinc-900 focus:outline-none resize-none"
                  />
                </div>
              </>
            )}

            {!isEditing && piggyBank.notes && (
              <div className="col-span-2">
                <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                  <FileText className="w-3 h-3" />
                  <span>Notes</span>
                </div>
                <p className="text-base font-light tracking-tight text-zinc-600">
                  {piggyBank.notes}
                </p>
              </div>
            )}

            {piggyBank.save_per_month && !isEditing && (
              <div className="col-span-2">
                <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-2">
                  Monthly Target
                </div>
                <span className="text-lg font-light tracking-tight text-zinc-900">
                  {piggyBank.currency_code === 'HKD' ? 'HK$' : piggyBank.currency_code}{' '}
                  {piggyBank.save_per_month.toLocaleString()} / month
                </span>
              </div>
            )}
          </div>

          {/* Edit Actions */}
          {isEditing && (
            <div className="flex gap-3 mb-8">
              <Button
                type="button"
                onClick={handleSave}
                disabled={updatePiggyBank.isPending}
                aria-busy={updatePiggyBank.isPending}
                className="flex-1 bg-zinc-900 text-white hover:bg-black"
              >
                {updatePiggyBank.isPending ? (
                  <>
                    <Spinner data-icon="inline-start" className="text-white" />
                    Save Changes
                  </>
                ) : (
                  'Save Changes'
                )}
              </Button>
              <Button
                variant="outline"
                onClick={() => {
                  setIsEditing(false)
                  setEditName(piggyBank.name)
                  setEditTargetAmount(piggyBank.target_amount?.toString() || '')
                  setEditTargetDate(piggyBank.target_date || '')
                  setEditNotes(piggyBank.notes || '')
                  const ids =
                    piggyBank.linked_accounts?.map((a) => a.id) ??
                    (piggyBank.account_id ? [piggyBank.account_id] : [])
                  setEditAccountIds(new Set(ids))
                  setEditCountLedgerBalanceIds(piggyLedgerInclusionInitial(piggyBank))
                  setAccountEditError(null)
                }}
              >
                Cancel
              </Button>
            </div>
          )}

          {/* Event History */}
          {!isEditing && (
            <div>
              <h3 className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-4">
                Transaction History
              </h3>

              {eventsLoading ? (
                <div className="space-y-3">
                  {[1, 2, 3].map((i) => (
                    <div key={i} className="h-14 bg-zinc-50 animate-pulse rounded" />
                  ))}
                </div>
              ) : events.length > 0 ? (
                <div className="space-y-2">
                  {events.map((event) => (
                    <EventRow key={event.id} event={event} />
                  ))}
                </div>
              ) : (
                <div className="text-center py-12 text-zinc-400">
                  <p className="text-sm font-light">No transactions yet</p>
                  <p className="text-xs mt-1 font-mono">
                    Add or withdraw money to see history here
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Delete Confirmation */}
        <AnimatePresence>
          {showDeleteConfirm && (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 bg-white/95 backdrop-blur-sm flex items-center justify-center p-8"
            >
              <div className="text-center max-w-sm">
                <Trash2 className="w-12 h-12 text-red-500 mx-auto mb-4" />
                <h3 className="text-xl font-light tracking-tight mb-2">
                  Delete "{piggyBank.name}"?
                </h3>
                <p className="text-zinc-500 mb-6 font-light">
                  This will remove the savings goal. Your account balance won't be affected.
                </p>
                <div className="flex gap-3">
                  <Button
                    variant="outline"
                    onClick={() => setShowDeleteConfirm(false)}
                    className="flex-1"
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    onClick={handleDelete}
                    disabled={deletePiggyBank.isPending}
                    aria-busy={deletePiggyBank.isPending}
                    className="flex-1 bg-red-600 text-white hover:bg-red-700"
                  >
                    {deletePiggyBank.isPending ? (
                      <>
                        <Spinner data-icon="inline-start" className="text-white" />
                        Delete
                      </>
                    ) : (
                      'Delete'
                    )}
                  </Button>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    </>
  )
}

function EventRow({ event }: { event: PiggyBankEvent }) {
  const isDeposit = event.amount > 0

  return (
    <div className="flex items-center justify-between py-3 px-4 bg-zinc-50/50 hover:bg-zinc-50 transition-colors rounded-lg">
      <div className="flex items-center gap-4">
        <div
          className={cn(
            'w-8 h-8 rounded-full flex items-center justify-center',
            isDeposit ? 'bg-emerald-100' : 'bg-red-100'
          )}
        >
          {isDeposit ? (
            <TrendingUp className="w-4 h-4 text-emerald-600" />
          ) : (
            <TrendingDown className="w-4 h-4 text-red-600" />
          )}
        </div>
        <div>
          <div className="text-base font-light tracking-tight text-zinc-900">
            {isDeposit ? 'Deposit' : 'Withdrawal'}
          </div>
          <div className="text-[10px] text-zinc-400 font-mono tracking-wide">
            {new Date(event.date).toLocaleDateString('en-US', {
              month: 'short',
              day: 'numeric',
              year: 'numeric',
            })}
          </div>
        </div>
      </div>

      <div
        className={cn(
          'font-light text-lg tracking-tight whitespace-nowrap tabular-nums',
          isDeposit ? 'text-emerald-600' : 'text-red-600'
        )}
      >
        {isDeposit ? '+' : ''}
        {event.currency === 'HKD' ? 'HK$' : event.currency}{' '}
        {Math.abs(event.amount).toLocaleString()}
      </div>
    </div>
  )
}
