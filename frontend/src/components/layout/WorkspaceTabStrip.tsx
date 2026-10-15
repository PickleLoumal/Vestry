import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { Cancel01Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useIsPresent } from 'motion/react'
import { type KeyboardEvent, forwardRef, useRef } from 'react'

import { cn } from '@/lib/utils'
import { APP_LAYOUT_SURFACE_CLASS } from './appLayoutSurface'
import type { WorkspaceTab } from './workspaceTabs'

function focusTab(tabId: string, refs: Map<string, HTMLButtonElement>) {
  requestAnimationFrame(() => refs.get(tabId)?.focus())
}

const AnimatedWorkspaceTab = forwardRef<
  HTMLDivElement,
  {
    tab: WorkspaceTab
    active: boolean
    buttonRef: (node: HTMLButtonElement | null) => void
    onKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => void
    onSelect: () => void
    onClose: () => void
  }
>(function AnimatedWorkspaceTab({ tab, active, buttonRef, onKeyDown, onSelect, onClose }, ref) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.div
      ref={ref}
      layout={reduceMotion ? false : 'position'}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.16, ease: [0.2, 0, 0, 1] }}
      role="presentation"
      aria-hidden={!isPresent || undefined}
      inert={!isPresent}
      className="group/tab relative h-[34px] min-w-[8.5rem] max-w-60 shrink-0"
      data-workspace-tab-item={tab.id}
    >
      <button
        ref={buttonRef}
        id={`workspace-tab-${tab.id}`}
        type="button"
        role="tab"
        aria-controls="workspace-tab-panel"
        aria-selected={active}
        tabIndex={active ? 0 : -1}
        data-workspace-tab={tab.id}
        className={cn(
          'electron-no-drag flex h-[34px] w-full items-center gap-2 border border-transparent px-3 pr-8 text-[13px] font-medium tracking-[-0.01em] outline-none transition-[background-color,border-color,color,box-shadow] focus-visible:ring-2 focus-visible:ring-border-strong',
          active
            ? cn(
                APP_LAYOUT_SURFACE_CLASS,
                'text-foreground dark:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.035),0_2px_6px_rgb(0_0_0/0.24)]'
              )
            : 'rounded-[10px] text-muted-foreground hover:bg-surface-pressed/35 hover:text-foreground'
        )}
        onClick={onSelect}
        onKeyDown={onKeyDown}
      >
        <HugeiconsIcon icon={tab.icon} size={15} strokeWidth={1.6} className="shrink-0" />
        <span className="min-w-0 flex-1 truncate text-left">{tab.label}</span>
      </button>
      <button
        type="button"
        tabIndex={-1}
        aria-label={`Close ${tab.label} tab`}
        className="electron-no-drag absolute top-1/2 right-2 flex size-5 -translate-y-1/2 items-center justify-center rounded-full text-subtle opacity-0 outline-none transition-[background-color,color,opacity] hover:bg-surface-pressed/60 hover:text-strong focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-border-strong group-hover/tab:opacity-100"
        onClick={onClose}
      >
        <HugeiconsIcon icon={Cancel01Icon} size={10} strokeWidth={1.8} aria-hidden />
      </button>
    </motion.div>
  )
})

export function WorkspaceTabStrip({
  activeTabId,
  className,
  onCloseTab,
  onCreateTab,
  onSelectTab,
  tabs,
}: {
  activeTabId: string
  className?: string
  onCloseTab: (tab: WorkspaceTab) => string
  onCreateTab: () => string
  onSelectTab: (tab: WorkspaceTab) => void
  tabs: WorkspaceTab[]
}) {
  const tabRefs = useRef(new Map<string, HTMLButtonElement>())

  const selectAndFocus = (tab: WorkspaceTab) => {
    onSelectTab(tab)
    focusTab(tab.id, tabRefs.current)
  }

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, tab: WorkspaceTab) => {
    const index = tabs.findIndex((candidate) => candidate.id === tab.id)
    let target: WorkspaceTab | undefined

    if (event.key === 'ArrowRight') target = tabs[(index + 1) % tabs.length]
    if (event.key === 'ArrowLeft') target = tabs[(index - 1 + tabs.length) % tabs.length]
    if (event.key === 'Home') target = tabs[0]
    if (event.key === 'End') target = tabs[tabs.length - 1]

    if (target) {
      event.preventDefault()
      selectAndFocus(target)
      return
    }

    if (event.key === 'Delete') {
      event.preventDefault()
      focusTab(onCloseTab(tab), tabRefs.current)
    }
  }

  return (
    <div
      className={cn(
        'electron-drag-region pointer-events-auto flex h-[34px] min-w-0 flex-1 items-center gap-1.5',
        className
      )}
      data-electron-drag-region
      data-workspace-tab-strip
    >
      <motion.div
        layoutScroll
        role="tablist"
        aria-label="Workspace tabs"
        className="scrollbar-hide flex min-w-0 items-center gap-1 overflow-x-auto -mx-1 px-1 py-0.5"
      >
        <AnimatePresence initial={false} mode="popLayout">
          {tabs.map((tab) => (
            <AnimatedWorkspaceTab
              key={tab.id}
              tab={tab}
              active={tab.id === activeTabId}
              buttonRef={(node) => {
                if (node) tabRefs.current.set(tab.id, node)
                else tabRefs.current.delete(tab.id)
              }}
              onSelect={() => onSelectTab(tab)}
              onKeyDown={(event) => handleTabKeyDown(event, tab)}
              onClose={() => focusTab(onCloseTab(tab), tabRefs.current)}
            />
          ))}
        </AnimatePresence>
      </motion.div>
      <button
        type="button"
        aria-label="New workspace tab"
        title="New tab"
        className="electron-no-drag flex size-8 shrink-0 items-center justify-center rounded-[9px] text-muted-foreground outline-none transition-colors hover:bg-surface-pressed/40 hover:text-foreground focus-visible:ring-2 focus-visible:ring-border-strong"
        onClick={() => focusTab(onCreateTab(), tabRefs.current)}
      >
        <HugeiconsIcon icon={PlusSignIcon} size={15} strokeWidth={1.7} aria-hidden />
      </button>
    </div>
  )
}
