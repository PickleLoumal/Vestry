import { cn } from '@/lib/utils'
import { Globe, LayoutList, MessageSquareText } from 'lucide-react'

export type ChatTranscriptView = 'answer' | 'facts' | 'sources'

const TABS: { id: ChatTranscriptView; label: string; icon: typeof MessageSquareText }[] = [
  { id: 'answer', label: 'Answer', icon: MessageSquareText },
  { id: 'facts', label: 'Facts', icon: LayoutList },
  { id: 'sources', label: 'Sources', icon: Globe },
]

interface ChatTranscriptTabsProps {
  value: ChatTranscriptView
  onChange: (value: ChatTranscriptView) => void
}

/**
 * Flat full-width transcript switcher (reference: minimal icon + label tabs, no pill chrome).
 */
export function ChatTranscriptTabs({ value, onChange }: ChatTranscriptTabsProps) {
  return (
    <nav
      className="w-full border-b border-zinc-200/80 bg-white"
      aria-label="Transcript view"
    >
      <div className="mx-auto flex max-w-6xl items-center px-8 md:px-16">
        <div className="flex min-w-0 items-center gap-8 md:gap-10" role="tablist">
          {TABS.map(({ id, label, icon: Icon }) => {
            const selected = value === id
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={selected}
                className={cn(
                  'flex shrink-0 items-center gap-2 border-b-2 py-3 text-[13px] font-medium transition-colors -mb-px',
                  selected
                    ? 'border-zinc-900 text-zinc-900'
                    : 'border-transparent text-zinc-500 hover:text-zinc-700'
                )}
                onClick={() => {
                  onChange(id)
                }}
              >
                <Icon className="size-3.5 shrink-0" strokeWidth={1.5} aria-hidden />
                {label}
              </button>
            )
          })}
        </div>
      </div>
    </nav>
  )
}
