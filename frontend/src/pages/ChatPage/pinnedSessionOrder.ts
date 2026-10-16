/** Saved IDs determine order; newly pinned chats retain the list's stable order. */
export function orderPinnedIds(ids: readonly string[], saved: readonly string[]) {
  const remaining = new Set(ids)
  const ordered = saved.filter((id) => remaining.delete(id))
  return [...ordered, ...ids.filter((id) => remaining.delete(id))]
}

/** Reorder only visible slots. Filtered-out chats never move relative to their slots. */
export function moveVisiblePinned(
  ids: readonly string[],
  visible: readonly string[],
  active: string,
  over: string,
  position?: 'before' | 'after'
) {
  const visibleSet = new Set(visible)
  const selected = ids.filter((id) => visibleSet.has(id))
  const from = selected.indexOf(active)
  const to = selected.indexOf(over)
  if (from < 0 || to < 0 || from === to) return [...ids]
  const [moved] = selected.splice(from, 1)
  const target = position ? selected.indexOf(over) + (position === 'after' ? 1 : 0) : to
  selected.splice(target, 0, moved)
  let index = 0
  return ids.map((id) => (visibleSet.has(id) ? selected[index++] : id))
}
