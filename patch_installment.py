import re

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'r') as f:
    content = f.read()

start_str = "const renderInstallmentCard = ("
end_str = "const buildDisplayRows = (item: ProposalItemView): ProposalFieldRow[] => {"

start_idx = content.find(start_str)
end_idx = content.find(end_str)

if start_idx == -1 or end_idx == -1:
    print("Could not find boundaries")
    exit(1)

new_code = """const renderInstallmentCard = (
  proposalGroup: ProposalGroupView,
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean,
  ledger: ProposalLedgerDraftCtx,
  missingRequiredTag: boolean
) => {
  const payload = item.current_revision.payload as Record<string, unknown>
  const details = item.current_revision.details as Record<string, unknown>
  const rows = isEditing ? buildDisplayRows(item) : buildInstallmentDisplayRows(item)

  const name = typeof payload.name === 'string' ? payload.name : itemPrimarySummary(item)
  const totalAmount = typeof payload.total_amount === 'number' ? payload.total_amount : null
  const currency = typeof payload.currency === 'string' ? payload.currency : 'HKD'
  const installmentsTotal = typeof payload.installments_total === 'number' ? payload.installments_total : null
  const frequency = typeof payload.frequency === 'string' ? payload.frequency : 'monthly'
  const installmentAmount = typeof payload.installment_amount === 'number' ? payload.installment_amount : null
  const startDate = typeof payload.start_date === 'string' ? payload.start_date : null
  const conversionContext = payload.conversion_context as Record<string, unknown> | undefined

  const policyFields = [
    { key: 'auto_post', label: 'Auto Post', tooltip: 'Future due charges post automatically' },
    { key: 'exclude_from_budget', label: 'Exclude from Budget', tooltip: 'Future installment charges excluded from budget analytics' },
    { key: 'exclude_from_ei', label: 'Exclude from EI', tooltip: 'Future installment charges excluded from EI analytics' },
  ]
  const policyKeys = policyFields.map(pf => pf.key)

  return (
    <div className="flex flex-col gap-6 pt-2">
      {/* Hero Section */}
      <div className="flex flex-col gap-4">
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1.5">
            <h3 className="text-xl font-semibold tracking-tight text-zinc-900">{name}</h3>
            {isEditing && (
              <div className="flex flex-wrap items-center gap-2 mt-1">
                {installmentsTotal && (
                  <Badge variant="secondary" className="rounded-md bg-zinc-100 text-zinc-600 px-2 py-0.5 text-xs font-normal">
                    {installmentsTotal} periods
                  </Badge>
                )}
                {frequency && (
                  <Badge variant="secondary" className="rounded-md bg-zinc-100 text-zinc-600 px-2 py-0.5 text-xs font-normal capitalize">
                    {frequency}
                  </Badge>
                )}
              </div>
            )}
          </div>
          <div className="flex flex-col items-end gap-2">
            {item.status === 'pending' && canEdit && editableFields.length > 0 && !isEditing ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8 rounded-full px-4 text-xs font-medium border-zinc-200 text-zinc-700 shadow-sm hover:bg-zinc-50"
                onClick={() => startEdit(item)}
              >
                Edit proposal
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      {/* Policy Pills */}
      <div className="flex flex-wrap gap-2">
        {policyFields.map(pf => {
          const isEditableRow = isEditing && editableFields.some(f => f.key === pf.key)
          const val = isEditableRow ? draftValues[pf.key] : payload[pf.key]
          const checked = Boolean(val)

          return (
            <label
              key={pf.key}
              title={pf.tooltip}
              className={cn(
                "inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium transition-all duration-200",
                checked
                  ? "border-zinc-200 bg-white text-zinc-900 shadow-[0_2px_10px_-4px_rgba(0,0,0,0.05)]"
                  : "border-transparent bg-zinc-100 text-zinc-500",
                isEditableRow ? "cursor-pointer hover:border-zinc-300" : "cursor-default"
              )}
            >
              <input
                type="checkbox"
                className={cn(
                  "size-3.5 rounded-sm border-zinc-300 text-zinc-900 focus:ring-zinc-900 focus:ring-offset-1 cursor-inherit transition-opacity",
                  !isEditableRow && "opacity-60"
                )}
                checked={checked}
                disabled={!isEditableRow}
                onChange={(e) => {
                  if (isEditableRow) {
                    setDraftValues((current) => ({ ...current, [pf.key]: e.target.checked }))
                  }
                }}
              />
              {pf.label}
            </label>
          )
        })}
      </div>

      {/* Lifecycle Visualization (Read Mode) */}
      {!isEditing && (
        <div className="flex flex-col gap-8 py-4">
          <div className="relative flex items-center justify-between gap-4 px-2 mt-2 mb-4">
            <div className="absolute left-[15%] right-[15%] top-1/2 h-px -translate-y-1/2 bg-zinc-200" />
            <div className="absolute left-[15%] right-[15%] top-1/2 h-px -translate-y-1/2 bg-emerald-500/30" />
            
            <div className="relative flex flex-col items-center gap-3 z-10 w-24">
              <div className="flex size-7 items-center justify-center rounded-full bg-zinc-50 ring-4 ring-white border border-zinc-200">
                <div className="size-2 rounded-full bg-zinc-400" />
              </div>
              <div className="flex flex-col items-center text-center">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">Start</span>
                <span className="text-xs font-medium text-zinc-900 mt-1">{startDate ? new Date(startDate).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '—'}</span>
              </div>
            </div>

            <div className="relative flex flex-col items-center gap-2.5 z-10 bg-white px-4">
              <Badge variant="secondary" className="rounded-full border border-emerald-200/60 bg-emerald-50/50 text-emerald-700 px-3.5 py-1 text-xs font-medium shadow-sm backdrop-blur-sm">
                {installmentsTotal || '—'} {frequency ? frequency.replace('ly', 's') : 'periods'}
              </Badge>
              <span className="text-xs font-medium tabular-nums text-zinc-600">
                {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency} / ea
              </span>
            </div>

            <div className="relative flex flex-col items-center gap-3 z-10 w-24">
              <div className="flex size-7 items-center justify-center rounded-full bg-emerald-50 ring-4 ring-white border border-emerald-200">
                <div className="size-2.5 rounded-full bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.6)]" />
              </div>
              <div className="flex flex-col items-center text-center">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">Total</span>
                <span className="text-sm font-semibold tabular-nums text-emerald-600 mt-1">
                  {totalAmount ? formatCellValue('amount', totalAmount) : '—'}
                </span>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-6 rounded-[1.5rem] bg-zinc-50/60 p-6 border border-zinc-100 shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]">
            {rows.filter(r => !['name', 'total_amount', 'currency', 'installments_total', 'frequency', 'installment_amount', 'start_date'].includes(r.key) && !policyKeys.includes(r.key)).map(row => {
              let displayValue = row.value
              if (row.key === 'account_id' && typeof details.account_display === 'string' && details.account_display) {
                displayValue = details.account_display
              } else if (row.key === 'category_id' && typeof details.category_display === 'string' && details.category_display) {
                displayValue = details.category_display
              }
              
              if (displayValue === '—' || !displayValue) return null

              return (
                <div key={row.key} className="flex flex-col gap-1.5">
                  <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">{row.label}</span>
                  <span className={cn("text-sm text-zinc-900", (row.key === 'amount' || row.key.endsWith('_amount') || row.key.endsWith('_total') || row.key.endsWith('_date')) && 'tabular-nums font-medium')}>{displayValue}</span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Form Grid (Edit Mode) */}
      {isEditing && (
        <div className="flex flex-col gap-6 pt-6 border-t border-zinc-100 mt-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-8 gap-y-6">
            {rows.map((row) => {
              if (policyKeys.includes(row.key)) return null
              const isEditableRow = editableFields.some(f => f.key === row.key)
              const draftValue = draftValues[row.key]
              
              return (
                <div key={row.key} className="flex flex-col gap-2">
                  <label className="text-[13px] font-medium text-zinc-700">{row.label}</label>
                  {isEditableRow ? (
                    renderInstallmentDraftControl(
                      row,
                      draftValue ?? initialDraftValueForField(item, row),
                      (next) =>
                        setDraftValues((current) => ({
                          ...current,
                          [row.key]: next,
                        })),
                      savingEdit,
                      ledger
                    )
                  ) : (
                    <div className="flex h-10 w-full items-center rounded-md border border-zinc-200 bg-zinc-50 px-3 text-sm text-zinc-500 shadow-sm">
                      {row.value}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
          
          <div className="flex flex-wrap items-center justify-between gap-4 pt-6 mt-2 border-t border-zinc-100">
            <div className="text-[13px] font-medium text-rose-500">
              {missingRequiredTag ? 'Please select a tag before saving.' : ''}
            </div>
            <div className="flex items-center gap-3">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={savingEdit}
                onClick={cancelEdit}
                className="h-9 rounded-full px-5 text-[13px] font-medium text-zinc-600 hover:text-zinc-900 hover:bg-zinc-100"
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={savingEdit || missingRequiredTag}
                aria-busy={savingEdit}
                onClick={() => void saveEdit(item)}
                className="h-9 rounded-full bg-zinc-900 px-6 text-[13px] font-medium text-white hover:bg-zinc-800 shadow-sm transition-transform active:scale-[0.98]"
              >
                {savingEdit ? 'Saving…' : 'Save changes'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Conversion Context */}
      {!isEditing && conversionContext && (
        <div className="border-t border-zinc-100 pt-5 mt-2">
          <p className="text-xs text-zinc-500 flex items-center gap-2">
            <span className="size-1.5 rounded-full bg-zinc-300" />
            Converted from statement
            {typeof conversionContext.statement_note === 'string' ? <span className="text-zinc-700 font-medium">{conversionContext.statement_note}</span> : ''}
            {typeof conversionContext.statement_amount === 'number' ? <span className="tabular-nums bg-zinc-100 px-1.5 py-0.5 rounded text-zinc-600">{formatCellValue('amount', conversionContext.statement_amount)}</span> : ''}
          </p>
        </div>
      )}
    </div>
  )
}
"""

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'w') as f:
    f.write(content[:start_idx] + new_code + "\n" + content[end_idx:])

print("Successfully patched ToolPermissionCard.tsx")
