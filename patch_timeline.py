import re

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'r') as f:
    content = f.read()

start_str = "      {/* Lifecycle Visualization (Read Mode) */}"
end_str = "      {/* Form Grid (Edit Mode) */}"

start_idx = content.find(start_str)
end_idx = content.find(end_str)

if start_idx == -1 or end_idx == -1:
    print("Could not find boundaries")
    exit(1)

new_code = """      {/* Lifecycle Visualization (Read Mode) */}
      {!isEditing && (
        <div className="flex flex-col gap-8 py-4">
          <div className="flex flex-col rounded-2xl bg-zinc-50/50 border border-zinc-100 p-5">
            <h4 className="text-[13px] font-medium text-zinc-900 mb-6">Installment schedule</h4>
            
            <div className="relative pl-3 flex flex-col gap-8">
              <div className="absolute left-[17px] top-4 bottom-4 w-px bg-zinc-200" />
              
              {/* Period #1 */}
              <div className="relative flex items-start gap-4">
                <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-zinc-900 ring-4 ring-zinc-50 border border-zinc-900">
                  <div className="size-1.5 rounded-full bg-white" />
                </div>
                <div className="flex flex-col gap-1">
                  <span className="text-[13px] font-medium text-zinc-900">Period #1</span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                  </span>
                  <span className="text-xs text-zinc-500 mt-0.5">
                    {startDate ? new Date(startDate).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '—'}
                  </span>
                </div>
              </div>

              {/* Period #2 to N-1 (if > 2) */}
              {installmentsTotal && installmentsTotal > 2 ? (
                <div className="relative flex items-start gap-4">
                  <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-zinc-50 ring-4 ring-zinc-50 border border-zinc-300">
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-[13px] font-medium text-zinc-900">Period #2 to #{installmentsTotal - 1}</span>
                    <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                      {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                    </span>
                    <span className="text-xs text-zinc-500 mt-0.5">Regular {frequency ? frequency.replace('ly', '') : 'monthly'} payments</span>
                  </div>
                </div>
              ) : null}

              {/* Period #N */}
              {installmentsTotal && installmentsTotal >= 2 ? (
                <div className="relative flex items-start gap-4">
                  <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-zinc-50 ring-4 ring-zinc-50 border border-zinc-300 border-dashed">
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-[13px] font-medium text-zinc-900">Period #{installmentsTotal}</span>
                    <span className="text-[11px] text-zinc-500 mb-0.5">Final installment</span>
                    <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                      {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                    </span>
                    <span className="text-xs text-zinc-500 mt-0.5">Pending</span>
                  </div>
                </div>
              ) : null}
            </div>
            
            <div className="mt-8 pt-4 border-t border-zinc-100 flex justify-between items-center">
               <span className="text-[13px] font-medium text-zinc-900">Total amount</span>
               <span className="text-base font-semibold tabular-nums text-zinc-900">
                 {totalAmount ? formatCellValue('amount', totalAmount) : '—'} {currency}
               </span>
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

"""

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'w') as f:
    f.write(content[:start_idx] + new_code + content[end_idx:])

print("Successfully patched visualization")
