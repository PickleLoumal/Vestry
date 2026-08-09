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
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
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
      layout="position"
      data-testid="queued-chat-input"
      data-queue-state={failed ? 'sendFailed' : delivery}
      initial={reducedMotion ? false : { height: 0, opacity: 0 }}
      animate={{ height: 'auto', opacity: isDragging ? 0.6 : 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reducedMotion ? 0 : 0.18 }}
      className="overflow-visible"
    >
      <div className="group flex min-h-9 items-center gap-1.5 rounded-[10px] px-1.5 text-[13px] tracking-[-0.01em] text-zinc-700 hover:bg-zinc-100/70">
        <button
          ref={setActivatorNodeRef}
          type="button"
          className="relative -ml-1.5 flex h-4 cursor-grab items-center justify-center pl-1.5 text-zinc-400 outline-none active:cursor-grabbing focus-visible:text-zinc-700"
          aria-label={`Reorder ${label}`}
          {...attributes}
          {...listeners}
        >
          <HugeiconsIcon icon={DragDropVerticalIcon} size={14} strokeWidth={1.55} />
        </button>

        <div className="flex min-w-0 flex-1 items-start gap-1.5">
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
            className="min-w-0 flex-1 truncate self-center leading-4 text-zinc-600"
            title={submission.query}
          >
            {submission.query}
          </span>
        </div>

        {failed || canSteer || pending ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={pending}
                className="h-7 gap-1 px-2 text-[12px] font-normal text-zinc-500"
                onClick={() => (failed ? onRetry(id) : onSteer(id))}
                aria-label={`${failed ? 'Retry' : 'Steer'} ${label}`}
              >
                <HugeiconsIcon icon={ArrowTurnForwardIcon} size={13} strokeWidth={1.6} />
                {failed ? 'Retry' : 'Steer'}
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-80 text-center leading-snug">
              <QueuePrimaryTooltip failed={failed} />
            </TooltipContent>
          </Tooltip>
        ) : null}

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={() => onDelete(id)}
          className="text-zinc-400 hover:text-zinc-700"
          aria-label={`Delete ${label}`}
        >
          <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.5} />
        </Button>

        <Popover open={menuOpen} onOpenChange={setMenuOpen}>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="bg-transparent text-zinc-400 hover:bg-transparent hover:text-zinc-700 aria-expanded:bg-transparent"
              aria-label={`More options for ${label}`}
            >
              <HugeiconsIcon icon={MoreHorizontalIcon} size={15} strokeWidth={1.5} />
            </Button>
          </PopoverTrigger>
          <VestrySelectionMenuContent
            align="end"
            side="top"
            sideOffset={6}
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
                onQueueingPreferenceChange(queue.queueingPreference === 'queue' ? 'steer' : 'queue')
              }}
            />
          </VestrySelectionMenuContent>
        </Popover>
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
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  )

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
        className="hide-scrollbar flex max-h-[30dvh] flex-col gap-px overflow-x-hidden overflow-y-auto px-3 py-1.5"
        aria-label="Queued chat inputs"
      >
        {queue.pausedReason === 'interrupted' ? (
          <div className="flex min-h-9 items-center gap-2 rounded-[10px] px-1.5 text-[13px] text-zinc-600">
            <span className="min-w-0 flex-1">Queue paused because you interrupted</span>
            <Button type="button" variant="ghost" size="sm" className="h-7" onClick={onResume}>
              Resume
            </Button>
          </div>
        ) : null}
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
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
    </TooltipProvider>
  )
}
