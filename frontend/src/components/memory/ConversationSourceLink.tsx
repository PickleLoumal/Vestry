import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'
import { customFetch } from '@/shared/api/fetcher'
import type { SessionTitleLookupResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { Chatting01Icon } from '@hugeicons/core-free-icons'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { Link } from 'react-router'

export function ConversationSourceLink({
  sessionId,
  onOpen,
  indented = false,
  variant = 'inline',
}: {
  sessionId: string
  onOpen?: (title: string) => void
  indented?: boolean
  variant?: 'inline' | 'title'
}) {
  const { data } = useQuery({
    queryKey: ['session-title', sessionId],
    queryFn: () =>
      customFetch<SessionTitleLookupResponse>('/agents/session-titles', {
        method: 'POST',
        body: { session_ids: [sessionId] },
      }),
    staleTime: 60_000,
  })
  const title = data?.titles?.[sessionId] || 'Past conversation'
  const icon = (
    <NavigationIcon icon="social" weight="light" classicIcon={Chatting01Icon} size={16} style={{ scale: 1.25 }} className="size-4 shrink-0" aria-hidden="true" />
  )
  if (onOpen)
    return (
      <VestrySelectionMenuOption
        className={indented ? 'group h-9' : 'group'}
        data-sidebar-title-row=""
        icon={indented ? undefined : icon}
        label={
          indented ? (
            <span className="flex min-w-0 items-center gap-2 pl-6">
              {icon}
              <SidebarTitle>{title}</SidebarTitle>
            </span>
          ) : (
            <SidebarTitle>{title}</SidebarTitle>
          )
        }
        onSelect={() => onOpen(title)}
        showCheck={false}
        selected={false}
        data-conversation-source={sessionId}
      />
    )
  return (
    <Link
      to={`/chat?session=${encodeURIComponent(sessionId)}`}
      title={title}
      data-conversation-source={sessionId}
      className={
        variant === 'title'
          ? 'flex min-w-0 items-center gap-2 text-foreground hover:text-foreground'
          : 'cw-source-heading text-secondary-text hover:text-foreground'
      }
    >
      {icon}
      <span className={variant === 'title' ? 'min-w-0 break-words' : 'cw-source-title'}>
        {title}
      </span>
    </Link>
  )
}
