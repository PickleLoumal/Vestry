import { customFetch } from '@/shared/api/fetcher'
import type { SessionTitleLookupResponse } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { MessageSquare } from 'lucide-react'
import { Link } from 'react-router'
import { VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'

export function ConversationSourceLink({ sessionId, onOpen }: { sessionId: string; onOpen?: (title: string) => void }) {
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
  const icon = <MessageSquare className="size-4 shrink-0" aria-hidden="true" />
  if (onOpen) return <VestrySelectionMenuOption icon={icon} label={title} onSelect={() => onOpen(title)} showCheck={false} selected={false} data-conversation-source={sessionId} />
  return (
    <Link
      to={`/chat?session=${encodeURIComponent(sessionId)}`}
      title={title}
      data-conversation-source={sessionId}
      className="cw-source-heading text-secondary-text hover:text-foreground"
    >
      {icon}
      <span className="cw-source-title">{title}</span>
    </Link>
  )
}
