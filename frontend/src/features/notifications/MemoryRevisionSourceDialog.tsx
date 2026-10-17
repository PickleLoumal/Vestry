import { MemorySourceDialogView } from '@/components/memory/MemorySourceDialogView'
import { customFetch } from '@/shared/api'
import type { ReadOutput, WikiRevisionReference } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'

export type SelectedMemoryReference = {
  topicId: string
  source: WikiRevisionReference
}

export function MemoryRevisionSourceDialog({
  notificationId,
  revisionKey,
  userId,
  selected,
  onClose,
}: {
  notificationId: number
  revisionKey?: string
  userId: string
  selected: SelectedMemoryReference | null
  onClose: () => void
}) {
  const evidence = useQuery({
    queryKey: [
      'notifications',
      userId,
      'memory-source',
      notificationId,
      revisionKey,
      selected?.topicId,
      selected?.source.citation,
    ],
    enabled: selected !== null,
    queryFn: ({ signal }) => {
      if (!selected) throw new Error('No reference selected')
      const params = new URLSearchParams({
        topic_id: selected.topicId,
        citation: String(selected.source.citation),
      })
      return customFetch<ReadOutput>(
        `/notifications/${notificationId}/memory-source?${params}`,
        {},
        signal
      )
    },
    staleTime: Number.POSITIVE_INFINITY,
  })
  return (
    <MemorySourceDialogView
      source={selected?.source ?? null}
      onClose={onClose}
      content={evidence.data?.content}
      isPending={evidence.isPending}
      isError={evidence.isError}
      onRetry={() => void evidence.refetch()}
      errorMessage="This reference is unavailable at this revision."
    />
  )
}
