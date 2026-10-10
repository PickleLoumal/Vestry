import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'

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
    <div className={cn(GROUPED_FORM_SURFACE_CLASS, className)}>
      <div className="flex h-[46px] items-center justify-between gap-6 px-4 text-[12px] hover:bg-surface-soft">
        <span className="text-strong">Model</span>
        <ChatModelEffortPicker
          model={modeId}
          onModelChange={onModeChange}
          ariaLabel="Model"
          className="-mr-1.5"
        />
      </div>
    </div>
  )
}
