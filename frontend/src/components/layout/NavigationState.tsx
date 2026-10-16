import {
  type Dispatch,
  type ReactNode,
  type SetStateAction,
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { type Location, useLocation } from 'react-router'

// Small snapshots only: no mounted page trees, query data, or persistent storage.
// The authenticated user boundary destroys this store on sign-out/account change.
type NavigationState = {
  values: Map<string, unknown>
  returnLocation: Location | null
}
const NavigationLocationContext = createContext<Location | null>(null)
const NavigationStateContext = createContext<NavigationState | null>(null)

export function NavigationStateProvider({ children }: { children: ReactNode }) {
  const [store] = useState<NavigationState>(() => ({ values: new Map(), returnLocation: null }))
  const location = useLocation()
  useLayoutEffect(() => {
    if (!location.pathname.startsWith('/settings') && location.pathname !== '/onboarding') {
      store.returnLocation = location
    }
  }, [location, store])
  return (
    <NavigationStateContext.Provider value={store}>
      <NavigationLocationContext.Provider value={location}>
        {children}
      </NavigationLocationContext.Provider>
    </NavigationStateContext.Provider>
  )
}

export function useAppReturnLocation() {
  return useContext(NavigationStateContext)?.returnLocation ?? null
}

/** Read saved controls at the instant a navigation intent occurs. */
export function useReadNavigationState() {
  const store = useContext(NavigationStateContext)
  return useCallback(
    <T,>(key: string, fallback: T): T =>
      store?.values.has(key) ? (store.values.get(key) as T) : fallback,
    [store]
  )
}

/** Retain a page's lightweight UI state while its route is unmounted. */
export function useNavigationState<T>(key: string, initial: T | (() => T)) {
  const store = useContext(NavigationStateContext)
  const [value, setValue] = useState<T>(() =>
    store?.values.has(key)
      ? (store.values.get(key) as T)
      : typeof initial === 'function'
        ? (initial as () => T)()
        : initial
  )
  const current = useRef(value)
  useLayoutEffect(() => {
    current.current = value
    store?.values.set(key, value)
  }, [key, store, value])
  const update = useCallback<Dispatch<SetStateAction<T>>>(
    (next) => {
      const resolved =
        typeof next === 'function' ? (next as (previous: T) => T)(current.current) : next
      current.current = resolved
      store?.values.set(key, resolved)
      setValue(resolved)
    },
    [key, store]
  )
  return [value, update] as const
}

/** Attach to the actual scroll owner; hash navigation retains precedence. */
export function useNavigationScroll<T extends HTMLElement>(key?: string) {
  const store = useContext(NavigationStateContext)
  const location = useContext(NavigationLocationContext)
  const scrollKey = key ?? location?.pathname ?? ''
  const skipRestore = Boolean(location?.hash)
  const ref = useRef<T>(null)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node || !store) return
    const saved = store.values.get(`scroll:${scrollKey}`)
    let restoring = !skipRestore && typeof saved === 'number' && saved > 0
    const restore = () => {
      if (!restoring || typeof saved !== 'number') return
      node.scrollTop = saved
      if (node.scrollHeight - node.clientHeight >= saved) restoring = false
    }
    const save = () => {
      if (!restoring) store.values.set(`scroll:${scrollKey}`, node.scrollTop)
    }
    const takeOver = () => {
      restoring = false
    }
    restore()
    // On a cold return wait for content height, without pulling the user back
    // after they start scrolling. This does not affect Chat's own anchoring.
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(restore)
    if (node.firstElementChild) observer?.observe(node.firstElementChild)
    node.addEventListener('scroll', save, { passive: true })
    node.addEventListener('wheel', takeOver, { passive: true })
    node.addEventListener('pointerdown', takeOver)
    node.addEventListener('keydown', takeOver)
    return () => {
      save()
      observer?.disconnect()
      node.removeEventListener('scroll', save)
      node.removeEventListener('wheel', takeOver)
      node.removeEventListener('pointerdown', takeOver)
      node.removeEventListener('keydown', takeOver)
    }
  }, [scrollKey, skipRestore, store])
  return ref
}
