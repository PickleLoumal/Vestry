import { ContextMenu } from '@base-ui/react/context-menu'
import { useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { useState, useEffect, type ReactElement } from 'react'
import { useNavigate } from 'react-router'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  Clock01Icon,
  Copy01Icon,
  LinkSquare02Icon,
  Mail01Icon,
  MailOpen01Icon,
  StarIcon,
  Delete02Icon,
  ArrowRight01Icon,
  Add01Icon,
} from '@hugeicons/core-free-icons'
import { toast } from 'sonner'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type { Notification, NotificationPage } from '@/shared/api/generated/model'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { VestryDatePicker } from '@/components/ui/VestryDatePicker'
import { WorkspaceFormDialog } from '@/components/ui/workspace-form-dialog'
import {
  VestryContextMenuContent as MenuPopup,
  VestryContextMenuItem as MenuItem,
  VestryContextMenuSubTrigger as MenuSubTrigger,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import { useNotificationRead, useNotificationState } from './hooks'
import { customSnoozeDate, parseSnooze, snoozePresets } from './snooze'

export function NotificationMenu({
  item,
  children,
  onRemoved,
  onRead,
}: {
  item: Notification
  children: ReactElement
  onRemoved: (id: number) => void
  onRead: (id: number, read: boolean) => void
}) {
  const timezone = useProfileTimezone()
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const [open, setOpen] = useState(false)
  const [custom, setCustom] = useState(false)
  const [text, setText] = useState('')
  const [parsed, setParsed] = useState<Date | null>(null)
  const [day, setDay] = useState('')
  const [time, setTime] = useState('09:00')
  const client = useQueryClient()
  const mutation = useNotificationState()
  const read = useNotificationRead()
  const next = useQuery({
    queryKey: ['notifications', me?.id, 'next-cycle', item.id],
    queryFn: ({ signal }) =>
      customFetch<{ at: string | null }>(`/notifications/${item.id}/next-cycle`, {}, signal),
    enabled:
      open && Boolean(item.source_id) && ['subscription', 'installment'].includes(item.category),
    staleTime: 0,
  })
  useEffect(() => {
    let active = true
    setParsed(null)
    if (text.trim())
      void parseSnooze(text.trim(), timezone).then((result) => {
        if (active) setParsed(result)
      })
    return () => {
      active = false
    }
  }, [text, timezone])
  const presets = open || custom ? snoozePresets(timezone) : []
  const dateLabel = (date: Date) =>
    date.toLocaleString(undefined, {
      timeZone: timezone,
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
  const fail = () => toast.error('Could not update notification')
  const snooze = (at: Date | null) =>
    mutation.mutate(
      { ids: [item.id], snoozed_until: at?.toISOString() ?? null },
      {
        onSuccess: () => {
          setCustom(false)
          if (at) onRemoved(item.id)
        },
        onError: fail,
      }
    )
  const toggleRead = () =>
    read.mutate(
      { ids: [item.id], read: !item.read_at },
      {
        onSuccess: () => onRead(item.id, !item.read_at),
        onError: fail,
      }
    )
  const markDisplayedRead = () => {
    const ids = [
      ...new Set(
        client
          .getQueriesData<InfiniteData<NotificationPage>>({
            queryKey: ['notifications', me?.id, 'list'],
            type: 'active',
          })
          .flatMap(
            ([, data]) =>
              data?.pages.flatMap((page) =>
                page.items.filter((row) => !row.read_at).map((row) => row.id)
              ) ?? []
          )
      ),
    ]
    if (ids.length) read.mutate({ ids, read: true }, { onError: fail })
  }
  const remove = () =>
    mutation.mutate(
      { ids: [item.id], delete: true },
      { onSuccess: () => onRemoved(item.id), onError: fail }
    )
  const favorite = () =>
    mutation.mutate({ ids: [item.id], favorite: !item.favorite }, { onError: fail })
  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      toast.error('Could not copy')
    }
  }
  const sourceUrl = new URL(item.href, window.location.href).href
  const customDate = customSnoozeDate(day, time, timezone)
  return (
    <>
      <ContextMenu.Root open={open} onOpenChange={setOpen}>
        <ContextMenu.Trigger render={children} />
        <MenuPopup>
          <MenuItem onClick={toggleRead} disabled={read.isPending}>
            {item.read_at ? <HugeiconsIcon icon={Mail01Icon} size={16} strokeWidth={1.6} aria-hidden /> : <HugeiconsIcon icon={MailOpen01Icon} size={16} strokeWidth={1.6} aria-hidden />}
            {item.read_at ? 'Mark as unread' : 'Mark as read'}
          </MenuItem>
          <MenuItem onClick={markDisplayedRead}>
            <HugeiconsIcon icon={MailOpen01Icon} size={16} strokeWidth={1.6} aria-hidden />
            Mark displayed as read
          </MenuItem>
          <MenuItem onClick={remove} disabled={mutation.isPending}>
            <HugeiconsIcon icon={Delete02Icon} size={16} strokeWidth={1.6} aria-hidden />
            Delete notification
          </MenuItem>
          <ContextMenu.SubmenuRoot>
            <MenuSubTrigger>
              <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
              Snooze
              <HugeiconsIcon icon={ArrowRight01Icon} size={16} strokeWidth={1.6} className="ml-auto" aria-hidden />
            </MenuSubTrigger>
            <MenuPopup>
              <div className="border-b border-border-soft pb-1 mb-1">
                <input
                  aria-label="Snooze until"
                  placeholder="Try: 4 pm, 2 days, in 5 weeks…"
                  className="h-8 w-full bg-transparent text-[13px] outline-none"
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                  onKeyDown={(event) => event.stopPropagation()}
                />
              </div>
              {parsed && parsed.getTime() > Date.now() && (
                <MenuItem onClick={() => snooze(parsed)}>
                  <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
                  {dateLabel(parsed)}
                </MenuItem>
              )}
              {presets.map(({ label, at }) => (
                <MenuItem key={label} onClick={() => snooze(at)}>
                  <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
                  {label}
                  <span className="ml-auto pl-4 text-xs text-muted-foreground">
                    {dateLabel(at)}
                  </span>
                </MenuItem>
              ))}
              {next.data?.at && (
                <MenuItem onClick={() => next.data?.at && snooze(new Date(next.data.at))}>
                  <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
                  Next cycle
                  <span className="ml-auto pl-4 text-xs text-muted-foreground">
                    {dateLabel(new Date(next.data.at))}
                  </span>
                </MenuItem>
              )}
              {item.snoozed_until && new Date(item.snoozed_until) > new Date() && (
                <MenuItem onClick={() => snooze(null)}>
                  <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
                  Cancel snooze
                </MenuItem>
              )}
              <MenuItem onClick={() => setCustom(true)}>
                <HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />
                Custom…
              </MenuItem>
            </MenuPopup>
          </ContextMenu.SubmenuRoot>
          <VestrySelectionMenuSeparator />
          <MenuItem onClick={favorite} disabled={mutation.isPending}>
            <HugeiconsIcon icon={StarIcon} size={16} strokeWidth={1.6} aria-hidden />
            {item.favorite ? 'Remove favorite' : 'Favorite'}
          </MenuItem>
          <ContextMenu.SubmenuRoot>
            <MenuSubTrigger>
              <HugeiconsIcon icon={Copy01Icon} size={16} strokeWidth={1.6} aria-hidden />
              Copy
              <HugeiconsIcon icon={ArrowRight01Icon} size={16} strokeWidth={1.6} className="ml-auto" aria-hidden />
            </MenuSubTrigger>
            <MenuPopup>
              <MenuItem onClick={() => void copy(sourceUrl)}>Copy link</MenuItem>
              <MenuItem onClick={() => void copy(item.title)}>Copy title</MenuItem>
              <MenuItem onClick={() => void copy(`${item.title}\n${item.body}`)}>
                Copy notification
              </MenuItem>
            </MenuPopup>
          </ContextMenu.SubmenuRoot>
          <VestrySelectionMenuSeparator />
          <MenuItem onClick={() => window.open(sourceUrl, '_blank', 'popup,noopener,noreferrer')}>
            <HugeiconsIcon icon={LinkSquare02Icon} size={16} strokeWidth={1.6} aria-hidden />
            Open in new window
          </MenuItem>
          <MenuItem
            onClick={() =>
              navigate(item.href, { state: { workspaceTabId: `tab-${crypto.randomUUID()}` } })
            }
          >
            <HugeiconsIcon icon={Add01Icon} size={16} strokeWidth={1.6} aria-hidden />
            Open in new tab
          </MenuItem>
        </MenuPopup>
      </ContextMenu.Root>
      {custom && (
        <WorkspaceFormDialog
          open
          onOpenChange={setCustom}
          title="Snooze until"
          maxWidthClassName="max-w-sm"
          onSubmit={(event) => {
            event.preventDefault()
            if (customDate) snooze(customDate)
          }}
          footer={
            <Button
              type="submit"
              size="sm"
              disabled={!customDate || customDate.getTime() <= Date.now() || mutation.isPending}
            >
              Snooze
            </Button>
          }
        >
          <div className="flex items-center gap-3">
            <VestryDatePicker value={day} onChange={setDay} ariaLabel="Snooze date" />
            <Input
              type="time"
              value={time}
              onChange={(event) => setTime(event.target.value)}
              aria-label="Snooze time"
              className="h-8 w-28"
            />
          </div>
          <p className="text-xs text-muted-foreground">{timezone}</p>
        </WorkspaceFormDialog>
      )}
    </>
  )
}
