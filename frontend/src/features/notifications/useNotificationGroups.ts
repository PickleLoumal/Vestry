import type { Notification } from '@/shared/api/generated/model'
import { useMemo, useState } from 'react'

/** Keep read feedback independent from group placement for the current inbox view. */
export function useNotificationGroups(items: Notification[], scope: string, placeholder: boolean) {
  const [snapshot, setSnapshot] = useState(() => ({
    items,
    scope,
    read: new Map(items.map((item) => [item.id, Boolean(item.read_at)])),
  }))
  let current = snapshot
  // A filter's placeholder still belongs to the previous view. Do not seed the
  // next view until its real response arrives. Prune IDs no longer loaded.
  if (!placeholder && (snapshot.items !== items || snapshot.scope !== scope)) {
    current = {
      items,
      scope,
      read: new Map(
        items.map((item) => [
          item.id,
          snapshot.scope === scope
            ? (snapshot.read.get(item.id) ?? Boolean(item.read_at))
            : Boolean(item.read_at),
        ])
      ),
    }
    setSnapshot(current)
  }
  const read = current.read
  return useMemo(() => {
    const unreadItems = items.filter((item) => !(read.get(item.id) ?? Boolean(item.read_at)))
    if (!unreadItems.length) return [{ label: null, items }]
    const readItems = items.filter((item) => read.get(item.id) ?? Boolean(item.read_at))
    return [
      { label: 'Unread' as const, items: unreadItems },
      ...(readItems.length ? [{ label: 'Read' as const, items: readItems }] : []),
    ]
  }, [items, read])
}
