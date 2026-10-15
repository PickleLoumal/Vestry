import { useCallback, useRef, useSyncExternalStore } from 'react'

type Visibility = { visible: boolean; generation: number }
let snapshot: Visibility = { visible: true, generation: 0 }
const listeners = new Set<() => void>()

export function getPageVisibility(): Visibility {
  const visible = typeof document === 'undefined' || document.visibilityState !== 'hidden'
  if (visible !== snapshot.visible) {
    snapshot = { visible, generation: snapshot.generation + 1 }
  }
  return snapshot
}

function changed() {
  getPageVisibility()
  for (const listener of listeners) listener()
}

export function subscribePageVisibility(listener: () => void) {
  if (listeners.size === 0) document.addEventListener('visibilitychange', changed)
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) document.removeEventListener('visibilitychange', changed)
  }
}

export function usePageVisibility() {
  return useSyncExternalStore(subscribePageVisibility, getPageVisibility, getPageVisibility)
}

/** Keep ingesting into the resident store; publish its latest view on return. */
export function useVisibleExternalStore<T>(
  subscribe: (listener: () => void) => () => void,
  getSnapshot: () => T
) {
  const retained = useRef({ getSnapshot, value: getSnapshot() })
  const read = useCallback(() => {
    if (retained.current.getSnapshot !== getSnapshot || getPageVisibility().visible) {
      retained.current = { getSnapshot, value: getSnapshot() }
    }
    return retained.current.value
  }, [getSnapshot])
  const listen = useCallback((notify: () => void) => {
    const publish = () => { if (getPageVisibility().visible) notify() }
    const unsubscribe = subscribe(publish)
    const unobserve = subscribePageVisibility(publish)
    return () => { unsubscribe(); unobserve() }
  }, [subscribe])
  return useSyncExternalStore(listen, read, read)
}
