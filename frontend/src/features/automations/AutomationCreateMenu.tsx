import { Button } from '@/components/ui/Button'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { Edit02Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'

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
  const [open, setOpen] = useState(false)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className={cn(
            'h-7 rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] border-border bg-background px-2.5 text-[12px]',
            triggerClassName
          )}
        >
          Create
          <HugeiconsIcon icon={ArrowDown01Icon} size={12} strokeWidth={1.8} />
        </Button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align={align}
        sideOffset={5}
        className={cn('w-48 pt-1 pb-1', className)}
      >
        <VestrySelectionMenuOption
          label="Create with AI"
          selected={false}
          showCheck={false}
          icon={<HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} />}
          onSelect={() => {
            setOpen(false)
            onCreateWithAI()
          }}
          data-testid="automation-create-open"
        />
        <VestrySelectionMenuOption
          label="Manual setup"
          selected={false}
          showCheck={false}
          icon={<HugeiconsIcon icon={Edit02Icon} size={13} strokeWidth={1.8} />}
          onSelect={() => {
            setOpen(false)
            onManualSetup()
          }}
          data-testid="automation-manual-create-open"
        />
      </VestrySelectionMenuContent>
    </Popover>
  )
}
