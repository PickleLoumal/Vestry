import { WebSearchGlobeIcon } from '@/components/icons/web-search-globe'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { BalanceScaleIcon, Message01Icon, MoreHorizontalIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export type ChatTranscriptView = 'answer' | 'facts' | 'sources'

interface ChatTranscriptViewMenuProps {
  value: ChatTranscriptView
  onChange: (value: ChatTranscriptView) => void
}

export function ChatTranscriptViewMenu({ value, onChange }: ChatTranscriptViewMenuProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Chat view menu"
          className="text-muted-foreground"
        >
          <HugeiconsIcon
            icon={MoreHorizontalIcon}
            strokeWidth={1.7}
            data-icon="inline-start"
            aria-hidden
          />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={6} className="w-36">
        <DropdownMenuGroup>
          <DropdownMenuItem
            data-active={value === 'answer'}
            className="data-[active=true]:bg-accent"
            onSelect={() => onChange('answer')}
          >
            <HugeiconsIcon icon={Message01Icon} strokeWidth={1.6} aria-hidden />
            Answer
          </DropdownMenuItem>
          <DropdownMenuItem
            data-active={value === 'facts'}
            className="data-[active=true]:bg-accent"
            onSelect={() => onChange('facts')}
          >
            <HugeiconsIcon icon={BalanceScaleIcon} strokeWidth={1.6} aria-hidden />
            Facts
          </DropdownMenuItem>
          <DropdownMenuItem
            data-active={value === 'sources'}
            className="data-[active=true]:bg-accent"
            onSelect={() => onChange('sources')}
          >
            <WebSearchGlobeIcon aria-hidden />
            Sources
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
