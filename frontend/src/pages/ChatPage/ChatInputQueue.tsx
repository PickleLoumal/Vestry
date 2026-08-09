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
  DragDropVerticalIcon,
  MessageMultiple01Icon,
  MoreHorizontalIcon,
  PencilEdit02Icon,
  QueueIcon,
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
  onReorder: (orderedIds: readonly string[]) => void
  onQueueingPreferenceChange: (preference: ChatQueueingPreference) => void
}

const quoted = (query: string): string => `“${query}”`

const QUEUE_ACTION_BUTTON =
  'inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-transparent text-zinc-500 select-none outline-none disabled:cursor-not-allowed disabled:opacity-40 enabled:hover:bg-zinc-100/80 data-[state=open]:bg-zinc-100/80'
const QUEUE_TEXT_BUTTON = `${QUEUE_ACTION_BUTTON} vestry-type-small px-2 py-0.5`
const QUEUE_ICON_BUTTON = `${QUEUE_ACTION_BUTTON} justify-center p-0.5`

interface ChatInputQueueRowProps {
  item: ChatTurnQueueItem
  queue: ChatTurnQueueSnapshot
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
      <span className="mt-1 block text-zinc-400">Edit or delete it if retry keeps failing</span>
    </>
  )
}

function ChatInputQueueRow({
  item,
  queue,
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
  } = useSortable({ id })

  return (
    <motion.div
      ref={setNodeRef}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      data-testid="queued-chat-input"
      data-queue-state={failed ? 'sendFailed' : delivery}
      initial={reducedMotion ? false : { height: 0, opacity: 0 }}
      animate={{ height: 'auto', opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reducedMotion ? 0 : 0.18 }}
      className="overflow-visible"
    >
      <div
        className={`vestry-type-small group flex min-w-0 items-center justify-between gap-2 py-0.5 ${isDragging ? 'opacity-60' : ''}`}
      >
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <button
            ref={setActivatorNodeRef}
            type="button"
            className="relative -ml-3 flex h-4 cursor-grab items-center justify-center pl-3 text-zinc-400 outline-none active:cursor-grabbing focus-visible:text-zinc-700"
            aria-label={`Reorder ${label}`}
            {...attributes}
            {...listeners}
          >
            <HugeiconsIcon
              icon={DragDropVerticalIcon}
              size={12}
              strokeWidth={1.55}
              className={`pointer-events-none absolute left-0 top-1/2 -translate-y-1/2 transition-opacity ${isDragging ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'}`}
            />
            <HugeiconsIcon icon={QueueIcon} size={12} strokeWidth={1.55} aria-hidden />
          </button>
          {failed ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span
                  className="mt-0.5 inline-flex shrink-0 text-amber-600"
                  aria-label="Queued message failed"
                >
                  <HugeiconsIcon icon={Alert02Icon} size={14} strokeWidth={1.55} />
                </span>
              </TooltipTrigger>
              <TooltipContent side="top" className="max-w-80 text-center leading-snug">
                <span className="block">This queued message could not be sent</span>
                <span className="mt-1 block text-zinc-400">
                  Retry, edit, or delete it to continue the queue
                </span>
              </TooltipContent>
            </Tooltip>
          ) : null}
          <span
            className="line-clamp-1 min-w-0 flex-1 self-center text-zinc-600"
            title={submission.query}
          >
            {submission.query}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                disabled={pending || (!failed && !canSteer)}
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
      <div
        className="border-b border-zinc-200/70 px-3 py-2 text-[12px] text-amber-700"
        role="alert"
      >
        {queue.unsupportedReason}
      </div>
    )
  }
  if (queue.items.length === 0) return null

  return (
    <TooltipProvider>
      <div
        className="relative min-w-0 overflow-clip rounded-t-2xl border-x border-t border-zinc-200/80 bg-white/70 text-zinc-900 backdrop-blur-sm"
        aria-label="Queued chat inputs"
      >
        <div className="hide-scrollbar flex max-h-[30dvh] flex-col gap-px overflow-x-hidden overflow-y-auto px-3 py-[5px]">
          {queue.pausedReason === 'interrupted' ? (
            <div className="vestry-type-small flex min-w-0 items-center justify-between gap-2 py-0.5 text-zinc-600">
              <span className="min-w-0 flex-1">Queue paused because you interrupted</span>
              <Button type="button" variant="ghost" size="sm" className="h-7" onClick={onResume}>
                Resume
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
