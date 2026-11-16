import type {
  ChatQueueingPreference,
  ChatTurnQueueItem,
  ChatTurnQueueSnapshot,
} from '@/components/chat/chatTurnQueue'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  DndContext,
  type DragEndEvent,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import { restrictToParentElement, restrictToVerticalAxis } from '@dnd-kit/modifiers'
import {
  SortableContext,
  arrayMove,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  Alert02Icon,
  ArrowTurnForwardIcon,
  BubbleChatAddIcon,
  Delete02Icon,
  MessageMultiple01Icon,
  MoreHorizontalIcon,
  PencilEdit02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useState } from 'react'

interface ChatInputQueueProps {
  queue: ChatTurnQueueSnapshot
  onSteer: (clientUserMessageId: string) => void
  onRetry: (clientUserMessageId: string) => void
  onDelete: (clientUserMessageId: string) => void
  onEdit: (clientUserMessageId: string) => void
  onOpenInSideChat: (clientUserMessageId: string) => void
  onResume: () => void
  onCheckStatus: () => void
  onReorder: (orderedIds: readonly string[]) => void
  onQueueingPreferenceChange: (preference: ChatQueueingPreference) => void
}

const quoted = (query: string): string => `“${query}”`

const QUEUE_ACTION_BUTTON =
  'inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-transparent text-muted-foreground select-none outline-none disabled:cursor-not-allowed disabled:opacity-40 enabled:hover:bg-muted/80 data-[state=open]:bg-muted/80'
const QUEUE_TEXT_BUTTON = `${QUEUE_ACTION_BUTTON} vestry-type-small px-2 py-0.5`
const QUEUE_ICON_BUTTON = `${QUEUE_ACTION_BUTTON} justify-center p-0.5`

/** Source-faithful queued-message glyph from Codex's queued-message-list chunk. */
function CodexQueuedMessageIcon() {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: decorative source-faithful glyph; the queued message text supplies its meaning
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="h-3.5 w-3.5 text-subtle/70"
      data-codex-queued-message-icon
      aria-hidden
    >
      <path
        d="M2.66797 11V3.33301C2.66797 2.96574 2.96574 2.66797 3.33301 2.66797C3.70028 2.66797 3.99805 2.96574 3.99805 3.33301V11C3.99805 11.7109 3.99894 12.2044 4.03027 12.5879C4.06098 12.9634 4.11776 13.175 4.19824 13.333L4.26856 13.459C4.44487 13.7465 4.69781 13.9808 5 14.1348L5.12988 14.1904C5.27366 14.2419 5.46311 14.2797 5.74512 14.3027C6.12864 14.3341 6.62197 14.335 7.33301 14.335H15L15.0674 14.3418L14.1123 13.3867L14.0273 13.2822C13.8571 13.0242 13.8854 12.6735 14.1123 12.4463C14.3397 12.2189 14.6911 12.1906 14.9492 12.3613L15.0537 12.4463L17.1367 14.5293C17.3964 14.7889 17.3963 15.21 17.1367 15.4697L15.0537 17.5537C14.794 17.8134 14.372 17.8134 14.1123 17.5537C13.8526 17.294 13.8526 16.872 14.1123 16.6123L15.0664 15.6582L15 15.665H7.33301C6.64392 15.665 6.08696 15.6647 5.63672 15.6279C5.23614 15.5952 4.87531 15.5309 4.53906 15.3867L4.39649 15.3193C3.87528 15.0538 3.43887 14.6502 3.13477 14.1543L3.0127 13.9365C2.82084 13.5599 2.74153 13.1541 2.7041 12.6963C2.66732 12.2461 2.66797 11.6889 2.66797 11ZM15.665 15C15.665 15.0226 15.6594 15.0444 15.6572 15.0664L15.7256 14.999L15.6572 14.9316C15.6595 14.9541 15.665 14.9769 15.665 15ZM11.666 8.91797L11.8008 8.93164C12.1036 8.99381 12.3311 9.2618 12.3311 9.58301C12.3311 9.90422 12.1036 10.1722 11.8008 10.2344L11.666 10.248H7.5C7.13273 10.248 6.83496 9.95028 6.83496 9.58301C6.83496 9.21574 7.13273 8.91797 7.5 8.91797H11.666ZM14.166 4.33496L14.3008 4.34863C14.6036 4.41083 14.8311 4.67881 14.8311 5C14.8309 5.32109 14.6035 5.58924 14.3008 5.65137L14.166 5.66504H7.5C7.13284 5.66504 6.83514 5.36712 6.83496 5C6.83496 4.63273 7.13273 4.33496 7.5 4.33496H14.166Z"
        fill="currentColor"
      />
    </svg>
  )
}

/** Exact six-dot handle used by the same Codex queued-message row. */
function CodexQueuedMessageDragHandleIcon({ visible }: { visible: boolean }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: decorative glyph inside the labelled drag activator
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={`pointer-events-none absolute left-0 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-subtle/70 transition-opacity ${
        visible ? 'opacity-100' : 'opacity-0 group-hover/queued-message:opacity-100'
      }`}
      data-queue-drag-handle-icon
      aria-hidden
    >
      <circle cx="9.5" cy="5.5" r="1.5" fill="currentColor" />
      <circle cx="9.5" cy="12" r="1.5" fill="currentColor" />
      <circle cx="9.5" cy="18.5" r="1.5" fill="currentColor" />
      <circle cx="14.5" cy="5.5" r="1.5" fill="currentColor" />
      <circle cx="14.5" cy="12" r="1.5" fill="currentColor" />
      <circle cx="14.5" cy="18.5" r="1.5" fill="currentColor" />
    </svg>
  )
}

interface ChatInputQueueRowProps {
  item: ChatTurnQueueItem
  queue: ChatTurnQueueSnapshot
  reorderable: boolean
  reducedMotion: boolean | null
  onSteer: (clientUserMessageId: string) => void
  onRetry: (clientUserMessageId: string) => void
  onDelete: (clientUserMessageId: string) => void
  onEdit: (clientUserMessageId: string) => void
  onOpenInSideChat: (clientUserMessageId: string) => void
  onQueueingPreferenceChange: (preference: ChatQueueingPreference) => void
}

function QueuePrimaryTooltip({ failed }: { failed: boolean }) {
  if (!failed) return <>Submit without interrupting the model</>
  return (
    <>
      <span className="block">Try sending this queued message again</span>
      <span className="mt-1 block text-subtle">Edit or delete it if retry keeps failing</span>
    </>
  )
}

function ChatInputQueueRow({
  item,
  queue,
  reorderable,
  reducedMotion,
  onSteer,
  onRetry,
  onDelete,
  onEdit,
  onOpenInSideChat,
  onQueueingPreferenceChange,
}: ChatInputQueueRowProps) {
  const { submission, delivery, pausedReason } = item
  const id = submission.clientUserMessageId
  const label = quoted(submission.query)
  const failed = pausedReason === 'sendFailed'
  const awaitingReceipt = pausedReason === 'awaitingReceipt'
  const pending = delivery === 'pendingStart' || delivery === 'pendingSteer'
  const canSteer = !pending && queue.activeTurnId !== null && queue.pausedReason === null
  const [menuOpen, setMenuOpen] = useState(false)
  const {
    attributes,
    listeners,
    setActivatorNodeRef,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id, disabled: !reorderable })

  const queuedMessageIcon = <CodexQueuedMessageIcon />
  const leadingIcon = reorderable ? (
    <button
      ref={setActivatorNodeRef}
      type="button"
      className="relative -ml-3 flex h-4 cursor-grab items-center justify-center pl-3 text-subtle outline-none active:cursor-grabbing focus-visible:text-strong"
      aria-label={`Reorder ${label}`}
      {...attributes}
      {...listeners}
    >
      <CodexQueuedMessageDragHandleIcon visible={isDragging} />
      {queuedMessageIcon}
    </button>
  ) : (
    <span className="relative -ml-3 flex h-4 items-center justify-center pl-3">
      {queuedMessageIcon}
    </span>
  )

  return (
    <motion.div
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      data-testid="queued-chat-input"
      data-queue-state={awaitingReceipt ? 'awaitingReceipt' : failed ? 'sendFailed' : delivery}
      initial={reducedMotion ? false : { height: 0, opacity: 0 }}
      animate={{ height: 'auto', opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reducedMotion ? 0 : 0.18 }}
      className="overflow-visible"
    >
      <div
        className={`vestry-type-small group/queued-message flex min-w-0 items-center justify-between gap-2 py-0.5 ${isDragging ? 'opacity-60' : ''}`}
      >
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          {leadingIcon}
          {failed ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span
                  className="mt-0.5 inline-flex shrink-0 text-amber-ink"
                  aria-label="Queued message failed"
                >
                  <HugeiconsIcon icon={Alert02Icon} size={14} strokeWidth={1.55} />
                </span>
              </TooltipTrigger>
              <TooltipContent side="top" className="max-w-80 text-center leading-snug">
                <span className="block">This queued message could not be sent</span>
                <span className="mt-1 block text-subtle">
                  Retry, edit, or delete it to continue the queue
                </span>
              </TooltipContent>
            </Tooltip>
          ) : null}
          <span
            className="line-clamp-1 min-w-0 flex-1 self-center text-secondary-text"
            title={submission.query}
          >
            {submission.query}
          </span>
          {awaitingReceipt ? (
            <output className="shrink-0 text-muted-foreground">Awaiting confirmation</output>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                disabled={pending || queue.pausedReason === 'awaitingReceipt' || (!failed && !canSteer)}
                className={QUEUE_TEXT_BUTTON}
                onClick={() => (failed ? onRetry(id) : onSteer(id))}
                aria-label={`${failed ? 'Retry' : 'Steer'} ${label}`}
              >
                <HugeiconsIcon
                  icon={ArrowTurnForwardIcon}
                  size={12}
                  strokeWidth={1.6}
                  aria-hidden
                />
                {failed ? 'Retry' : 'Steer'}
              </button>
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-80 text-center leading-snug">
              <QueuePrimaryTooltip failed={failed} />
            </TooltipContent>
          </Tooltip>

          <button
            type="button"
            disabled={awaitingReceipt}
            onClick={() => onDelete(id)}
            className={QUEUE_ICON_BUTTON}
            aria-label={`Delete ${label}`}
          >
            <HugeiconsIcon icon={Delete02Icon} size={12} strokeWidth={1.5} aria-hidden />
          </button>

          <Popover open={menuOpen} onOpenChange={setMenuOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                disabled={awaitingReceipt}
                className={QUEUE_ICON_BUTTON}
                aria-label={`More options for ${label}`}
              >
                <HugeiconsIcon icon={MoreHorizontalIcon} size={12} strokeWidth={1.5} aria-hidden />
              </button>
            </PopoverTrigger>
            <VestrySelectionMenuContent
              align="end"
              side="bottom"
              sideOffset={1}
              className="w-48 pt-1 pb-1"
            >
              <VestrySelectionMenuOption
                label="Edit message"
                selected={false}
                showCheck={false}
                icon={<HugeiconsIcon icon={PencilEdit02Icon} size={15} strokeWidth={1.5} />}
                onSelect={() => {
                  setMenuOpen(false)
                  onEdit(id)
                }}
              />
              <VestrySelectionMenuOption
                label="Open in side chat"
                selected={false}
                showCheck={false}
                icon={<HugeiconsIcon icon={BubbleChatAddIcon} size={15} strokeWidth={1.5} />}
                onSelect={() => {
                  setMenuOpen(false)
                  onOpenInSideChat(id)
                }}
              />
              <VestrySelectionMenuOption
                label={
                  queue.queueingPreference === 'queue' ? 'Turn off queueing' : 'Turn on queueing'
                }
                selected={false}
                showCheck={false}
                icon={<HugeiconsIcon icon={MessageMultiple01Icon} size={15} strokeWidth={1.5} />}
                onSelect={() => {
                  setMenuOpen(false)
                  onQueueingPreferenceChange(
                    queue.queueingPreference === 'queue' ? 'steer' : 'queue'
                  )
                }}
              />
            </VestrySelectionMenuContent>
          </Popover>
        </div>
      </div>
    </motion.div>
  )
}

export function ChatInputQueue({
  queue,
  onSteer,
  onRetry,
  onDelete,
  onEdit,
  onOpenInSideChat,
  onResume,
  onCheckStatus,
  onReorder,
  onQueueingPreferenceChange,
}: ChatInputQueueProps) {
  const reducedMotion = useReducedMotion()
  const messageIds = queue.items.map((item) => item.submission.clientUserMessageId)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))

  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const from = messageIds.indexOf(String(active.id))
    const to = messageIds.indexOf(String(over.id))
    if (from < 0 || to < 0) return
    onReorder(arrayMove(messageIds, from, to))
  }

  if (!queue.supported) {
    return (
      <div className="border-b border-border/70 px-3 py-2 text-[12px] text-amber-ink" role="alert">
        {queue.unsupportedReason}
      </div>
    )
  }
  if (queue.items.length === 0) return null

  return (
    <TooltipProvider>
      <div
        className="vestry-chat-composer-surface relative min-w-0 overflow-clip rounded-t-[20px] border text-foreground"
        aria-label="Queued chat inputs"
      >
        <div className="hide-scrollbar flex max-h-[30dvh] flex-col gap-px overflow-x-hidden overflow-y-auto px-3 py-[5px]">
          {queue.pausedReason === 'interrupted' ? (
            <div className="vestry-type-small flex min-w-0 items-center justify-between gap-2 py-0.5 text-secondary-text">
              <span className="min-w-0 flex-1">Queue paused because you interrupted</span>
              <Button type="button" variant="ghost" size="sm" className="h-7" onClick={onResume}>
                Resume
              </Button>
            </div>
          ) : null}
          {queue.pausedReason === 'awaitingReceipt' ? (
            <div className="vestry-type-small flex min-w-0 items-center justify-between gap-2 py-0.5 text-secondary-text">
              <span className="min-w-0 flex-1">
                Waiting for confirmation from this conversation
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7"
                onClick={onCheckStatus}
              >
                Check status
              </Button>
            </div>
          ) : null}
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            modifiers={[restrictToVerticalAxis, restrictToParentElement]}
            onDragEnd={handleDragEnd}
          >
            <SortableContext items={messageIds} strategy={verticalListSortingStrategy}>
              <AnimatePresence initial={false}>
                {queue.items.map((item) => (
                  <ChatInputQueueRow
                    key={item.submission.clientUserMessageId}
                    item={item}
                    queue={queue}
                    reorderable={queue.items.length > 1 && queue.pausedReason !== 'awaitingReceipt'}
                    reducedMotion={reducedMotion}
                    onSteer={onSteer}
                    onRetry={onRetry}
                    onDelete={onDelete}
                    onEdit={onEdit}
                    onOpenInSideChat={onOpenInSideChat}
                    onQueueingPreferenceChange={onQueueingPreferenceChange}
                  />
                ))}
              </AnimatePresence>
            </SortableContext>
          </DndContext>
        </div>
      </div>
    </TooltipProvider>
  )
}
