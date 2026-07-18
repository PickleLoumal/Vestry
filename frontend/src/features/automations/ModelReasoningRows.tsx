import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import { ChevronDown } from 'lucide-react'

/**
 * Details-table Model row that opens the same connected Model → Effort
 * cascade menu as ChatInput (GLM 5.2 / 5.1 only; effort options follow model).
 */
export function AutomationModelRows({
  modeId,
  onModeChange,
  className,
}: {
  modeId: string
  onModeChange: (modeId: string) => void
  className?: string
}) {
  return (
    <div className={cn('overflow-hidden rounded-2xl border border-zinc-200', className)}>
      <div className="flex h-[46px] items-center justify-between gap-6 px-4 text-[12px] hover:bg-zinc-50">
        <span className="text-zinc-700">Model</span>
        <ChatModelEffortPicker
          model={modeId}
          onModelChange={onModeChange}
          ariaLabel="Model"
          trigger={({ open, providerLabel, effortLabel, showEffortBadge }) => (
            <button
              type="button"
              aria-label="Model"
              className={cn(
                'group -mr-1.5 flex h-7 items-center gap-1 rounded-full px-2',
                'text-[13px] font-normal text-zinc-500 select-none transition-colors',
                'hover:bg-zinc-100 data-[state=open]:bg-zinc-100'
              )}
            >
              <span className="text-zinc-600">{providerLabel}</span>
              {showEffortBadge ? (
                <span className="font-normal text-zinc-400">{effortLabel}</span>
              ) : null}
              <ChevronDown
                size={12}
                strokeWidth={1.5}
                className={cn(
                  'shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                  open && 'rotate-180 opacity-100'
                )}
              />
            </button>
          )}
        />
      </div>
    </div>
  )
}
