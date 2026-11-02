import { motion } from 'motion/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'

type Action = {
  label: string
  icon?: ReactNode
  disabled?: boolean
  onSelect: () => void
}

export function PluginActionsMenu({
  name,
  compact = false,
  actions,
}: { name: string; compact?: boolean; actions: Action[] }) {
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    const closeOutside = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [open])

  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: nested native buttons own keyboard interaction; the wrapper prevents card navigation.
    <div className="relative" ref={menuRef} onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
      <button
        aria-label={`More actions for ${name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        className={`no-drag inline-flex cursor-interaction items-center justify-center gap-1 rounded-lg border border-transparent whitespace-nowrap select-none text-token-text-tertiary enabled:hover:bg-token-list-hover-background data-[state=open]:bg-token-list-hover-background focus:outline-none focus-visible:ring-1 focus-visible:ring-token-focus-border ${compact ? 'size-7' : 'size-8'} p-0`}
        data-state={open ? 'open' : 'closed'}
        onClick={() => setOpen((value) => !value)}
        type="button"
      >
        <svg aria-hidden="true" className="size-5" fill="currentColor" viewBox="0 0 20 20">
          <circle cx="4.5" cy="10" r="1.25" />
          <circle cx="10" cy="10" r="1.25" />
          <circle cx="15.5" cy="10" r="1.25" />
        </svg>
      </button>
      {open && (
        <motion.div
          animate={{ opacity: 1, scale: 1, y: 0 }}
          aria-label={`${name} actions`}
          className="absolute top-[calc(100%+4px)] right-0 z-50 w-44 origin-top-right rounded-xl border border-token-border bg-token-main-surface-primary p-1 shadow-lg"
          initial={{ opacity: 0, scale: 0.98, y: -2 }}
          role="menu"
          transition={{ duration: 0.12, ease: 'easeOut' }}
        >
          {actions.map((action) => (
            <button
              key={action.label}
              className="flex h-8 w-full items-center gap-2 rounded-lg px-2 text-left text-sm text-token-foreground hover:bg-token-list-hover-background disabled:cursor-not-allowed disabled:opacity-40"
              disabled={action.disabled}
              onClick={() => { setOpen(false); action.onSelect() }}
              role="menuitem"
              type="button"
            >
              {action.icon}
              {action.label}
            </button>
          ))}
        </motion.div>
      )}
    </div>
  )
}
