import { WebSearchGlobeIcon } from '@/components/icons/web-search-globe'
import { cn } from '@/lib/utils'
import { type LucideIcon, Quote, Scale } from 'lucide-react'

export type ChatTranscriptView = 'answer' | 'facts' | 'sources'

const TABS: { id: ChatTranscriptView; label: string; icon: LucideIcon | 'globe' }[] = [
  { id: 'answer', label: 'Answer', icon: Quote },
  { id: 'facts', label: 'Facts', icon: Scale },
  { id: 'sources', label: 'Sources', icon: 'globe' },
]

interface ChatTranscriptTabsProps {
  value: ChatTranscriptView
  onChange: (value: ChatTranscriptView) => void
}

/**
 * Flat full-width transcript switcher (reference: minimal icon + label tabs, no pill chrome).
 * Column width matches the answer transcript (`max-w-3xl` + shared page gutters).
 */
export function ChatTranscriptTabs({ value, onChange }: ChatTranscriptTabsProps) {
  return (
    <nav className="w-full border-b border-zinc-200/80 bg-white" aria-label="Transcript view">
      <div className="px-8 md:px-16">
        <div
          className="mx-auto flex w-full max-w-3xl min-w-0 items-center gap-8 md:gap-10"
          role="tablist"
        >
          {TABS.map(({ id, label, icon }) => {
            const selected = value === id
            const LucideTabIcon = typeof icon !== 'string' ? icon : null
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
                {LucideTabIcon ? (
                  <LucideTabIcon className="size-3.5 shrink-0" strokeWidth={1.5} aria-hidden />
                ) : (
                  <WebSearchGlobeIcon
                    className={cn(
                      'size-3.5 shrink-0 transition-opacity',
                      !selected && 'opacity-70'
                    )}
                    aria-hidden
                  />
                )}
                {label}
              </button>
            )
          })}
        </div>
      </div>
    </nav>
  )
}
