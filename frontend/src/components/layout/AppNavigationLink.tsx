import { preloadMenuPage } from '@/routePages'
import { useContext, useEffect, useRef } from 'react'
import { Link, type LinkProps } from 'react-router'
import { usePrefetchNavigationData } from './navigationPrefetch'
import { SidebarDestinationContext } from './sidebarDestination'

/** Preserve normal anchor semantics while warming only the intended destination. */
export function AppNavigationLink({
  onClick,
  onPointerEnter,
  onPointerLeave,
  onFocus,
  onBlur,
  children,
  ...props
}: LinkProps & { 'data-sidebar-destination'?: boolean }) {
  const selectedPath = useContext(SidebarDestinationContext)
  const current =
    props['data-sidebar-destination'] && selectedPath !== undefined
      ? typeof props.to === 'string' && props.to.split('?')[0] === selectedPath
        ? 'page'
        : undefined
      : props['aria-current']
  const prefetchData = usePrefetchNavigationData()
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const cancel = () => {
    clearTimeout(timer.current)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  const warm = () => {
    cancel()
    if (props['aria-disabled'] || typeof props.to !== 'string') return
    void preloadMenuPage(props.to).catch(() => {})
    // QueryClient owns freshness and in-flight deduplication. Never prefetch the
    // full journal, financial report, or all settings on a casual pass across the menu.
    prefetchData(props.to)
  }
  return (
    <Link
      {...props}
      aria-current={current}
      onPointerEnter={(event) => {
        onPointerEnter?.(event)
        if (!event.defaultPrevented && event.pointerType !== 'touch') {
          cancel()
          timer.current = setTimeout(warm, 100)
        }
      }}
      onPointerLeave={(event) => {
        onPointerLeave?.(event)
        cancel()
      }}
      onFocus={(event) => {
        onFocus?.(event)
        if (!event.defaultPrevented) warm()
      }}
      onBlur={(event) => {
        onBlur?.(event)
        cancel()
      }}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented || props.reloadDocument || props.download) return
        warm()
      }}
    >
      {children}
    </Link>
  )
}
