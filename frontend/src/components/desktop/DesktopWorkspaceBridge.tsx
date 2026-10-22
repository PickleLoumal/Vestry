import { useUserAuth } from '@/contexts/UserAuthContext'
import { useEffect } from 'react'
import { useLocation } from 'react-router'

function focusSelector(target: HTMLElement): string | null {
  if (target.id) return `#${CSS.escape(target.id)}`
  const name = target.getAttribute('name')
  if (name) return `${target.tagName.toLowerCase()}[name="${CSS.escape(name)}"]`
  const testId = target.getAttribute('data-testid')
  if (testId) return `[data-testid="${CSS.escape(testId)}"]`
  if (!target.matches('textarea, [contenteditable="true"]')) return null
  const candidate = target.matches('[contenteditable="true"]')
    ? '[contenteditable="true"]'
    : 'textarea'
  return document.querySelectorAll(candidate).length === 1 ? candidate : null
}

/** Persist only a control locator, never its value or the user's draft. */
export function DesktopWorkspaceBridge() {
  const location = useLocation()
  const { me } = useUserAuth()
  useEffect(() => {
    if (!window.vestryDesktop || !me?.id) return
    const focusKey = `vestry:desktop-focus:${me.id}`
    const route = location.pathname + location.search
    let observer: MutationObserver | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    const stopRestoring = () => {
      observer?.disconnect()
      observer = undefined
      if (timer) clearTimeout(timer)
    }
    try {
      const saved = JSON.parse(localStorage.getItem(focusKey) ?? 'null')
      if (saved?.route === route && typeof saved.selector === 'string') {
        const restore = () => {
          const target = document.querySelector<HTMLElement>(saved.selector)
          if (!target || !target.getClientRects().length || target.matches(':disabled')) return
          if (document.activeElement !== document.body && document.activeElement !== target) {
            stopRestoring()
            return
          }
          target.focus({ preventScroll: true })
          stopRestoring()
        }
        observer = new MutationObserver(restore)
        observer.observe(document.getElementById('root') ?? document.body, {
          subtree: true,
          childList: true,
        })
        timer = setTimeout(stopRestoring, 10_000)
        restore()
      }
    } catch {
      /* Unavailable storage or a removed control does not block startup. */
    }
    const remember = (event: FocusEvent) => {
      const target = event.target
      if (!(target instanceof HTMLElement) || target.matches('input[type=password]')) return
      const selector = focusSelector(target)
      if (!selector) return
      try {
        localStorage.setItem(focusKey, JSON.stringify({ route, selector }))
      } catch {
        /* Optional workspace state. */
      }
    }
    document.addEventListener('focusin', remember)
    document.addEventListener('pointerdown', stopRestoring, { once: true })
    document.addEventListener('keydown', stopRestoring, { once: true })
    return () => {
      stopRestoring()
      document.removeEventListener('focusin', remember)
      document.removeEventListener('pointerdown', stopRestoring)
      document.removeEventListener('keydown', stopRestoring)
    }
  }, [location.pathname, location.search, me?.id])
  return null
}
