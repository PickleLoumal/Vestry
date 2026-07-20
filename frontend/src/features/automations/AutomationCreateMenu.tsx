import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import {
  PlusSignIcon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'

const DEFAULT_AI_PREFILL =
  'Help me create an Automation. Ask for any missing schedule or capability details.'

export function automationCreateAiPrefill(prefill?: string) {
  return prefill ?? DEFAULT_AI_PREFILL
}

type AutomationCreateMenuProps = {
  onCreateWithAI: () => void
  onManualSetup: () => void
  className?: string
  triggerClassName?: string
  align?: 'start' | 'center' | 'end'
}

export function AutomationCreateMenu({
  onCreateWithAI,
  onManualSetup,
  className,
  triggerClassName,
  align = 'end',
}: AutomationCreateMenuProps) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className={cn(
            'h-7 rounded-lg border-zinc-200 bg-white px-2.5 text-[12px]',
            triggerClassName
          )}
        >
          Create
          <HugeiconsIcon icon={ArrowDown01Icon} size={12} strokeWidth={1.8} />
        </Button>
      </PopoverTrigger>
      <PopoverContent align={align} sideOffset={5} className={cn('w-48 rounded-xl p-1.5', className)}>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onCreateWithAI}
          className="w-full justify-start rounded-lg text-[12px]"
          data-testid="automation-create-open"
        >
          <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} />
          Create with AI
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onManualSetup}
          className="w-full justify-start rounded-lg text-[12px]"
          data-testid="automation-manual-create-open"
        >
          Manual setup
        </Button>
      </PopoverContent>
    </Popover>
  )
}
