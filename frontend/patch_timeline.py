import re

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'r') as f:
    content = f.read()

# Find the visualization block
start_str = "      {/* Lifecycle Visualization (Read Mode) */}"
end_str = "      {/* Form Grid (Edit Mode) */}"

start_idx = content.find(start_str)
end_idx = content.find(end_str)

if start_idx == -1 or end_idx == -1:
    print("Could not find boundaries")
    exit(1)

# We want a vertical timeline that looks like the "分期付款时间表" image
# Without colors (use grayscale).
# Only show Start (Period #1) and End (Period #N) + Next if applicable,
# but since it's a proposal, we just show "分期 #1" and "分期 #N".
# Let's simplify to Period #1 and Period #N.
# It should be a vertical line connecting circles.

new_code = """      {/* Lifecycle Visualization (Read Mode) */}
      {!isEditing && (
        <div className="flex flex-col gap-6 py-4">
          <div className="flex flex-col rounded-2xl bg-zinc-50/50 border border-zinc-100 p-5">
            <h4 className="text-[13px] font-medium text-zinc-900 mb-5">Installment Schedule</h4>
            
            <div className="relative pl-3 flex flex-col gap-6">
              {/* Vertical line connecting nodes */}
              <div className="absolute left-[17px] top-4 bottom-4 w-px bg-zinc-200" />
              
              {/* Period #1 */}
              <div className="relative flex items-start gap-4">
                <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-zinc-900 ring-4 ring-zinc-50 border border-zinc-900">
                  <div className="size-1 rounded-full bg-white" />
                </div>
                <div className="flex flex-col gap-1">
                  <span className="text-[13px] font-medium text-zinc-900">Period #1</span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                  </span>
                  <span className="text-xs text-zinc-500 mt-1">
                    {startDate ? new Date(startDate).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '—'}
                  </span>
                </div>
              </div>

              {/* Gap indicator (Dashed line overlaying the solid line, or just let it represent the middle periods) */}
              <div className="relative flex items-start gap-4">
                <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-white ring-4 ring-zinc-50 border border-zinc-300">
                </div>
                <div className="flex flex-col gap-1">
                  <span className="text-[13px] font-medium text-zinc-900">Period #2 to #{installmentsTotal ? installmentsTotal - 1 : 'N'}</span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                  </span>
                  <span className="text-xs text-zinc-500 mt-1">Regular monthly payments</span>
                </div>
              </div>

              {/* Period #N */}
              <div className="relative flex items-start gap-4">
                <div className="relative z-10 flex size-[11px] mt-1.5 items-center justify-center rounded-full bg-white ring-4 ring-zinc-50 border border-zinc-300 border-dashed">
                </div>
                <div className="flex flex-col gap-1">
                  <span className="text-[13px] font-medium text-zinc-900">Period #{installmentsTotal || 'N'}</span>
                  <span className="text-xs text-zinc-500 mb-1">Final installment</span>
                  <span className="text-[15px] font-medium tabular-nums text-zinc-900">
                    {installmentAmount ? formatCellValue('amount', installmentAmount) : '—'} {currency}
                  </span>
                  <span className="text-xs text-zinc-500 mt-1">Pending</span>
                </div>
              </div>
            </div>
            
            <div className="mt-6 pt-4 border-t border-zinc-100 flex justify-between items-center">
               <span className="text-[13px] text-zinc-500">Total amount</span>
               <span className="text-base font-medium tabular-nums text-zinc-900">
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
