import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { VestryCard } from '@/components/ui/VestryCard'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import {
  GETTING_STARTED_CHECKLIST_STORAGE_PREFIX,
  scopedUserStorageKey,
} from '@/shared/userStorage'
import {
  Calendar03Icon,
  CircleIcon,
  DashboardSpeed01Icon,
  Target02Icon,
  Tick02Icon,
  TransactionIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { type CSSProperties, useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import {
  NEW_USER_CHECKLIST_DARK_BACKGROUND,
  NEW_USER_CHECKLIST_L2_BLUE_BACKGROUND,
} from './checklistVisuals'

type ChecklistItem = {
  title: string
  description: string
  href: string
  action: string
  previewIcon: IconSvgElement
}

function chatPromptHref(prompt: string) {
  const query = new URLSearchParams({ new: '1', prefill: prompt })
  return `/chat?${query.toString()}`
}

const CHECKLIST_ITEMS: readonly ChecklistItem[] = [
  {
    title: 'Set your first budget',
    description: 'Set monthly spending targets and see what remains before the month closes.',
    href: chatPromptHref(
      'Help me set my first monthly budget based on my income, recurring expenses, and recent spending. Ask me for any details you still need.'
    ),
    action: 'Plan my budget',
    previewIcon: DashboardSpeed01Icon,
  },
  {
    title: 'Add your first subscription',
    description: 'Record a recurring subscription and keep track of upcoming payments.',
    href: chatPromptHref(
      'Help me add my first subscription in Vestry. Ask me for the service name, amount, currency, billing frequency, next payment date, and payment account you need.'
    ),
    action: 'Add a subscription',
    previewIcon: Calendar03Icon,
  },
  {
    title: 'Record your first transaction',
    description: 'Add your first transaction to begin building your ledger history.',
    href: chatPromptHref(
      'Help me record my first transaction in Vestry. Ask me for the account, amount, date, merchant, and category you need.'
    ),
    action: 'Record a transaction',
    previewIcon: TransactionIcon,
  },
  {
    title: 'Create your first goal',
    description: 'Turn a financial priority into a goal and track your progress.',
    href: chatPromptHref(
      'Help me create my first financial goal in Vestry. Ask what I want to achieve and clarify any timing, target amount, currency, or funding details needed. Use the financial information I confirmed during onboarding and my current finances to assess a realistic plan, then prepare a goal proposal for my approval.'
    ),
    action: 'Create a goal',
    previewIcon: Target02Icon,
  },
]

type PersistedChecklistState = {
  completedItems: ReadonlySet<string>
  dismissed: boolean
}

function checklistStorageKey(userId: string) {
  return scopedUserStorageKey(GETTING_STARTED_CHECKLIST_STORAGE_PREFIX, userId)
}

function loadChecklistState(userId: string): PersistedChecklistState {
  if (typeof window === 'undefined') return { completedItems: new Set(), dismissed: false }
  try {
    const raw = window.localStorage.getItem(checklistStorageKey(userId))
    if (!raw) return { completedItems: new Set(), dismissed: false }
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== 'object' || parsed === null) {
      return { completedItems: new Set(), dismissed: false }
    }
    const stored = parsed as { completedItems?: unknown; dismissed?: unknown }
    const validTitles = new Set(CHECKLIST_ITEMS.map((item) => item.title))
    const completedItems = Array.isArray(stored.completedItems)
      ? new Set(
          stored.completedItems.filter((title): title is string => {
            return typeof title === 'string' && validTitles.has(title)
          })
        )
      : new Set<string>()
    return { completedItems, dismissed: stored.dismissed === true }
  } catch {
    return { completedItems: new Set(), dismissed: false }
  }
}

function persistChecklistState(userId: string, state: PersistedChecklistState) {
  try {
    window.localStorage.setItem(
      checklistStorageKey(userId),
      JSON.stringify({ completedItems: [...state.completedItems], dismissed: state.dismissed })
    )
  } catch {
    // Persistence is optional; the mounted checklist still retains its state.
  }
}

function ChecklistRow({
  item,
  complete,
  prefersReducedMotion,
  onToggle,
  onPreview,
}: {
  item: ChecklistItem
  complete: boolean
  prefersReducedMotion: boolean | null
  onToggle: () => void
  onPreview: () => void
}) {
  return (
    <li>
      <button
        type="button"
        className="group -mx-3 flex h-9 w-[calc(100%+1.5rem)] items-center gap-3 rounded-[8px] px-3 text-left text-[14px] font-normal tracking-[-0.01em] outline-none transition-colors hover:bg-muted/90 focus-visible:bg-muted/90 focus-visible:ring-2 focus-visible:ring-border-strong"
        onClick={onToggle}
        onMouseEnter={complete ? undefined : onPreview}
        onFocus={complete ? undefined : onPreview}
        aria-pressed={complete}
      >
        <span className="relative size-4 shrink-0" aria-hidden>
          <AnimatePresence initial={false} mode="popLayout">
            <motion.span
              key={complete ? 'complete' : 'incomplete'}
              className="absolute inset-0"
              initial={prefersReducedMotion ? false : { opacity: 0, scale: 0.6 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={prefersReducedMotion ? undefined : { opacity: 0, scale: 0.75 }}
              transition={{ duration: prefersReducedMotion ? 0 : 0.18 }}
            >
              {complete ? (
                <span className="flex size-4 items-center justify-center rounded-full bg-inverse">
                  <HugeiconsIcon
                    icon={Tick02Icon}
                    size={10}
                    strokeWidth={2.3}
                    className="text-inverse-foreground"
                  />
                </span>
              ) : (
                <HugeiconsIcon
                  icon={CircleIcon}
                  size={16}
                  strokeWidth={1.5}
                  className="text-disabled transition-colors group-hover:text-disabled"
                />
              )}
            </motion.span>
          </AnimatePresence>
        </span>
        <span className="min-w-0 leading-5">
          <span className="relative inline-block max-w-full">
            <span className={`transition-colors ${complete ? 'text-subtle' : 'text-foreground'}`}>
              {item.title}
            </span>
            <motion.span
              className="pointer-events-none absolute left-0 top-1/2 h-px bg-surface-strong"
              initial={false}
              animate={{ width: complete ? '100%' : '0%' }}
              transition={{
                duration: prefersReducedMotion ? 0 : 0.22,
                ease: [0.22, 1, 0.36, 1],
              }}
              aria-hidden
            />
          </span>
        </span>
      </button>
    </li>
  )
}

function ChecklistPreview({
  item,
  prefersReducedMotion,
  onStart,
}: {
  item: ChecklistItem
  prefersReducedMotion: boolean | null
  onStart: () => void
}) {
  return (
    <motion.div
      className="w-[280px]"
      initial={prefersReducedMotion ? false : { opacity: 0, x: 8, scale: 0.98 }}
      animate={{ opacity: 1, x: 0, scale: 1 }}
      exit={prefersReducedMotion ? undefined : { opacity: 0, x: 5, scale: 0.99 }}
      transition={{ duration: prefersReducedMotion ? 0 : 0.18, ease: [0.22, 1, 0.36, 1] }}
    >
      <aside
        className="rounded-[18px] bg-background p-4 text-foreground shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.045),0_22px_60px_-28px_rgba(0,0,0,calc(0.28*var(--shadow-strength)))]"
        aria-label={`${item.title} preview`}
      >
        <div
          className="flex h-32 items-center justify-center rounded-[14px] bg-[image:var(--checklist-preview-background)] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.48)] dark:bg-[image:var(--checklist-preview-background-dark)] dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.055)]"
          style={
            {
              '--checklist-preview-background': NEW_USER_CHECKLIST_L2_BLUE_BACKGROUND,
              '--checklist-preview-background-dark': NEW_USER_CHECKLIST_DARK_BACKGROUND,
            } as CSSProperties
          }
        >
          <span className="flex size-10 items-center justify-center rounded-[12px] border border-white/60 bg-background/[0.45] shadow-[0_8px_24px_-14px_rgba(39,39,42,0.28),inset_0_1px_0_rgba(255,255,255,0.72)] backdrop-blur-md dark:border-white/10 dark:bg-white/[0.045] dark:shadow-[0_8px_20px_-10px_rgba(0,0,0,0.5),inset_0_1px_0_rgba(255,255,255,0.06)]">
            <HugeiconsIcon
              icon={item.previewIcon}
              size={22}
              strokeWidth={1.35}
              className="text-subtle dark:text-secondary-text"
              aria-hidden
            />
          </span>
        </div>
        <h2 className="mt-4 text-[14px] font-semibold leading-5 tracking-[-0.01em] text-foreground">
          {item.title}
        </h2>
        <p className="mt-2 text-[13px] leading-5 text-muted-foreground">{item.description}</p>
        <Link
          to={item.href}
          onClick={onStart}
          className="relative mt-4 inline-flex h-7 items-center rounded-[7px] bg-inverse px-2 text-[13px] font-medium text-inverse-foreground shadow-[0_1px_2px_rgba(0,0,0,calc(0.16*var(--shadow-strength)))] outline-none transition-[background-color,scale] after:absolute after:-inset-1.5 after:content-[''] hover:bg-inverse active:scale-[0.96] focus-visible:ring-2 focus-visible:ring-subtle/60"
        >
          {item.action}
        </Link>
      </aside>
    </motion.div>
  )
}

type GettingStartedChecklistProps = {
  className?: string
  userId: string
}

export function GettingStartedChecklist({ className, userId }: GettingStartedChecklistProps) {
  const titleId = useId()
  const itemsId = useId()
  const [persistedState, setPersistedState] = useState<PersistedChecklistState>(() =>
    loadChecklistState(userId)
  )
  const [isExpanded, setIsExpanded] = useState(true)
  const [previewItem, setPreviewItem] = useState<ChecklistItem | null>(null)
  const previewCloseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const prefersReducedMotion = useReducedMotion()
  const { completedItems, dismissed: isDismissed } = persistedState

  function cancelPreviewClose() {
    if (previewCloseTimerRef.current === null) return
    clearTimeout(previewCloseTimerRef.current)
    previewCloseTimerRef.current = null
  }

  function schedulePreviewClose() {
    cancelPreviewClose()
    previewCloseTimerRef.current = setTimeout(() => {
      setPreviewItem(null)
      previewCloseTimerRef.current = null
    }, 60)
  }

  useEffect(
    () => () => {
      if (previewCloseTimerRef.current !== null) {
        clearTimeout(previewCloseTimerRef.current)
      }
    },
    []
  )

  function toggleItem(title: string) {
    setPersistedState((current) => {
      const completedItems = new Set(current.completedItems)
      if (completedItems.has(title)) completedItems.delete(title)
      else completedItems.add(title)
      const next = { ...current, completedItems }
      persistChecklistState(userId, next)
      return next
    })
  }

  function skipChecklist() {
    setPreviewItem(null)
    setPersistedState((current) => {
      const next = { ...current, dismissed: true }
      persistChecklistState(userId, next)
      return next
    })
  }

  const allComplete = completedItems.size === CHECKLIST_ITEMS.length

  // Once every step is checked, the checklist marks itself done and leaves after
  // a beat, long enough to see the progress ring close.
  useEffect(() => {
    if (!allComplete || isDismissed) return
    const timer = setTimeout(() => {
      setPreviewItem(null)
      setPersistedState((current) => {
        const next = { ...current, dismissed: true }
        persistChecklistState(userId, next)
        return next
      })
    }, 900)
    return () => clearTimeout(timer)
  }, [allComplete, isDismissed, userId])

  if (isDismissed) return null

  return (
    <Popover open={previewItem !== null}>
      <PopoverAnchor asChild>
        <div
          className={cn('relative w-full font-sans text-foreground', className)}
          onMouseEnter={cancelPreviewClose}
          onMouseLeave={schedulePreviewClose}
        >
          <section aria-labelledby={titleId}>
            <VestryCard className={cn(isExpanded ? 'px-4 pt-4 pb-1' : 'px-3 py-2')}>
              {isExpanded ? (
                <>
                  <div className="flex items-start justify-between gap-4">
                    <InstallmentProgressRing
                      current={completedItems.size}
                      total={CHECKLIST_ITEMS.length}
                      size={20}
                      radius={8}
                      strokeWidth={2.5}
                      trackClassName="stroke-sky-100"
                      indicatorClassName="stroke-sky-ink"
                    />
                    <button
                      type="button"
                      className="-mr-1 -mt-1 flex size-7 items-center justify-center rounded-[8px] text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                      onClick={() => {
                        setIsExpanded(false)
                        setPreviewItem(null)
                      }}
                      aria-expanded
                      aria-controls={itemsId}
                      aria-label="Collapse getting started checklist"
                    >
                      <HugeiconsIcon
                        icon={ArrowDown01Icon}
                        size={18}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                    </button>
                  </div>

                  <div className="mt-3">
                    <h2
                      id={titleId}
                      className="text-[14px] font-semibold leading-5 tracking-[-0.01em] text-foreground"
                    >
                      Getting Started
                    </h2>
                    <p className="text-[14px] font-normal leading-5 tracking-[-0.01em] text-muted-foreground">
                      {completedItems.size}/{CHECKLIST_ITEMS.length} steps completed
                    </p>
                  </div>
                </>
              ) : (
                <button
                  type="button"
                  className="flex h-7 w-full items-center gap-2 rounded-[8px] text-left outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                  onClick={() => {
                    setIsExpanded(true)
                    setPreviewItem(null)
                  }}
                  aria-expanded={false}
                  aria-controls={itemsId}
                  aria-label="Expand getting started checklist"
                >
                  <InstallmentProgressRing
                    current={completedItems.size}
                    total={CHECKLIST_ITEMS.length}
                    size={16}
                    radius={6}
                    strokeWidth={2}
                    trackClassName="stroke-sky-100"
                    indicatorClassName="stroke-sky-ink"
                  />
                  <span
                    id={titleId}
                    className="mr-auto truncate text-[14px] font-semibold leading-5 tracking-[-0.01em] text-foreground"
                  >
                    Getting Started
                  </span>
                  <span className="flex size-5 shrink-0 items-center justify-center text-muted-foreground">
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      size={18}
                      strokeWidth={1.7}
                      className="-rotate-90"
                      aria-hidden
                    />
                  </span>
                </button>
              )}

              <AnimatePresence initial={false}>
                {isExpanded ? (
                  <motion.div
                    id={itemsId}
                    key="checklist-items"
                    initial={prefersReducedMotion ? false : { height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={prefersReducedMotion ? undefined : { height: 0, opacity: 0 }}
                    transition={{
                      duration: prefersReducedMotion ? 0 : 0.24,
                      ease: [0.22, 1, 0.36, 1],
                    }}
                    className="-mx-3 overflow-hidden px-3"
                  >
                    <ol className="mt-3" aria-label="Vestry setup checklist">
                      {CHECKLIST_ITEMS.map((item) => (
                        <ChecklistRow
                          key={item.title}
                          item={item}
                          complete={completedItems.has(item.title)}
                          prefersReducedMotion={prefersReducedMotion}
                          onToggle={() => {
                            toggleItem(item.title)
                            setPreviewItem(null)
                          }}
                          onPreview={() => setPreviewItem(item)}
                        />
                      ))}
                    </ol>
                    <button
                      type="button"
                      className="-mx-3 flex h-8 w-[calc(100%+1.5rem)] items-center justify-center rounded-[12px] text-[12px] font-normal text-subtle outline-none transition-colors hover:bg-muted/70 hover:text-secondary-text focus-visible:ring-2 focus-visible:ring-border-strong"
                      onClick={skipChecklist}
                      onMouseEnter={() => setPreviewItem(null)}
                      onFocus={() => setPreviewItem(null)}
                    >
                      Skip
                    </button>
                  </motion.div>
                ) : null}
              </AnimatePresence>
            </VestryCard>
          </section>
        </div>
      </PopoverAnchor>

      {previewItem ? (
        <PopoverContent
          side="right"
          align="start"
          sideOffset={16}
          collisionPadding={16}
          onOpenAutoFocus={(event) => event.preventDefault()}
          onMouseEnter={cancelPreviewClose}
          onMouseLeave={schedulePreviewClose}
          className="relative z-[300] w-auto border-0 bg-transparent p-0 shadow-none before:absolute before:right-full before:top-0 before:h-full before:w-5 before:content-[''] data-[state=closed]:animate-none data-[state=open]:animate-none"
        >
          <ChecklistPreview
            item={previewItem}
            prefersReducedMotion={prefersReducedMotion}
            onStart={() => {
              const title = previewItem.title
              setPersistedState((current) => {
                const completedItems = new Set(current.completedItems)
                completedItems.add(title)
                const next = { ...current, completedItems }
                persistChecklistState(userId, next)
                return next
              })
            }}
          />
        </PopoverContent>
      ) : null}
    </Popover>
  )
}
