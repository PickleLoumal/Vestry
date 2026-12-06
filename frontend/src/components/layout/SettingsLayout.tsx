import { useEffect, useRef } from 'react'
import { Outlet, useLocation } from 'react-router'

/** Reveal the destination of a settings search once its controls are mounted. */
export function SettingsLayout() {
  const location = useLocation()
  const content = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const root = content.current
    if (!root || !location.hash) return
    let id: string
    try {
      id = decodeURIComponent(location.hash.slice(1))
    } catch {
      return
    }
    let highlighted: HTMLElement | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    const reveal = () => {
      const node = document.getElementById(id)
      if (!node || !root.contains(node)) return false
      highlighted = node.closest<HTMLElement>('.settings-target') ?? node
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      highlighted.scrollIntoView?.({ block: 'center', behavior: reduced ? 'instant' : 'smooth' })
      highlighted.setAttribute('data-settings-highlight', '')
      const control = node.matches('input,textarea,button')
        ? node
        : node.querySelector<HTMLElement>('input,textarea,button,[role="combobox"]')
      ;(control ?? highlighted).focus({ preventScroll: true })
      timer = setTimeout(() => highlighted?.removeAttribute('data-settings-highlight'), 2200)
      return true
    }
    const observer = new MutationObserver(() => {
      if (reveal()) observer.disconnect()
    })
    // Query-backed panes can mount their setting after navigation finishes.
    if (!reveal()) observer.observe(root, { childList: true, subtree: true })
    return () => {
      observer.disconnect()
      clearTimeout(timer)
      highlighted?.removeAttribute('data-settings-highlight')
    }
  }, [location.hash, location.key])

  return (
    <div ref={content} className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <Outlet />
    </div>
  )
}
