import {
  type ReactNode,
  type RefObject,
  Suspense,
  createContext,
  use,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
} from 'react'
import { useLocation } from 'react-router'
import './workspace-page.css'

export const NavigationReadiness = createContext<
  ((href: string, firstScreenOnly: boolean) => Promise<void> | undefined) | null
>(null)

type PendingRoute = { href: string; since: number; data?: Promise<void> }

/** History changes before a concurrent route (and its lazy modules) commits.
 * Keep feedback local to the outlet, including native Back/Forward navigation. */
export function WorkspacePageBoundary({
  children,
}: {
  children: ReactNode
}) {
  const frame = useRef<HTMLDivElement>(null)
  const pending = useRef<PendingRoute | null>(null)
  const prepare = useContext(NavigationReadiness)
  const committedPath = useRef('')
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const clear = useCallback(() => {
    clearTimeout(timer.current)
    pending.current = null
    if (frame.current) {
      frame.current.inert = false
      frame.current.removeAttribute('aria-busy')
    }
  }, [])

  useLayoutEffect(() => {
    const history = (window as Window & { navigation?: EventTarget }).navigation
    function update() {
      const { pathname, search } = window.location
      const href = pathname + search
      if (pathname === committedPath.current) {
        clear()
      } else if (frame.current && pending.current?.href !== href) {
        clearTimeout(timer.current)
        // A superseding destination continues the already-visible loading interval.
        const target: PendingRoute = { href, since: pending.current?.since ?? performance.now() }
        pending.current = target
        target.data = prepare?.(href, true)
        // A cache hit may settle before React even tries the destination.
        // Suspense only needs a promise while the first-screen read is pending.
        target.data?.then(() => {
          target.data = undefined
        })
        frame.current.inert = true
        frame.current.setAttribute('aria-busy', 'true')
      }
    }
    history?.addEventListener('currententrychange', update)
    return () => {
      history?.removeEventListener('currententrychange', update)
      clear()
    }
  }, [clear, prepare])

  const ready = useCallback(
    (pathname: string, href: string) => {
      committedPath.current = pathname
      if (pending.current?.href !== href) return
      const elapsed = performance.now() - pending.current.since
      if (elapsed >= 900 && elapsed < 1500) {
        clearTimeout(timer.current)
        timer.current = setTimeout(clear, 1500 - elapsed)
      } else {
        clear()
      }
    },
    [clear]
  )

  return (
    <div className="workspace-page-boundary" ref={frame}>
      <div className="workspace-page-content">
        <Suspense fallback={<div className="workspace-page-placeholder" aria-busy="true" />}>
          {children}
          <CommittedRoute pending={pending} onCommit={ready} />
        </Suspense>
      </div>
    </div>
  )
}

function CommittedRoute({
  pending,
  onCommit,
}: {
  pending: RefObject<PendingRoute | null>
  onCommit: (pathname: string, href: string) => void
}) {
  const { pathname, search } = useLocation()
  const href = pathname + search
  const data = pending.current?.href === href ? pending.current.data : undefined
  if (data) use(data)
  useLayoutEffect(() => onCommit(pathname, href), [onCommit, pathname, href])
  return null
}
