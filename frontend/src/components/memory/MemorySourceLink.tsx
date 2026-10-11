import { useUserAuth } from '@/contexts/UserAuthContext'
import { useMemoryWiki } from '@/hooks/useMemoryFiles'
import { BookOpen02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Link } from 'react-router'
import { VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'

export function MemorySourceLink({
  id,
  note,
  title: sourceTitle,
  onOpen,
}: {
  id: string
  note: string
  title?: string | null
  onOpen?: (title: string) => void
}) {
  const { me } = useUserAuth()
  const { data } = useMemoryWiki(sourceTitle ? null : (me?.id ?? null))
  const title =
    sourceTitle ?? data?.pages.find((page) => page.id === id)?.title ?? (note || 'Memory')
  const icon = <HugeiconsIcon icon={BookOpen02Icon} size={16} className="shrink-0" aria-hidden="true" />
  if (onOpen)
    return (
      <VestrySelectionMenuOption
        icon={icon}
        label={title}
        onSelect={() => onOpen(title)}
        showCheck={false}
        selected={false}
        data-memory-source={id}
      />
    )
  return (
    <Link
      to={`/memory?topic=${encodeURIComponent(id)}`}
      title={note}
      data-memory-source={id}
      className="cw-source-heading text-secondary-text hover:text-foreground"
    >
      {icon}
      <span className="cw-source-title">{title}</span>
    </Link>
  )
}
