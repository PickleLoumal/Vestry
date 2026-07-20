export function UnreadIndicator({
  isUnread,
  label,
}: {
  isUnread: boolean
  label: string
}) {
  if (!isUnread) return null

  return (
    <span role="status" aria-label={label} className="size-1.5 shrink-0 rounded-full bg-blue-500" />
  )
}
