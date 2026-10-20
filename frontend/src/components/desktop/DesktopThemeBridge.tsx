import { useTheme } from 'next-themes'
import { useEffect } from 'react'

/** Native menus/dialogs follow the same preference as the document. */
export function DesktopThemeBridge() {
  const { theme = 'system', resolvedTheme } = useTheme()
  useEffect(() => {
    if (theme !== 'light' && theme !== 'dark' && theme !== 'system') return
    void window.vestryDesktop?.setThemeSource?.(theme).catch((error: unknown) => {
      console.warn('Unable to synchronize native appearance.', error)
    })
  }, [theme])
  useEffect(() => {
    if (!window.vestryDesktop || !resolvedTheme) return
    let secondFrame = 0
    const firstFrame = requestAnimationFrame(() => {
      secondFrame = requestAnimationFrame(() => {
        const color = getComputedStyle(document.documentElement).getPropertyValue('--shell').trim()
        if (/^#[\da-f]{6}$/i.test(color)) {
          void window.vestryDesktop?.setWorkspaceBackground?.(color).catch(console.warn)
        }
        void window.vestryDesktop?.reportBootstrap?.().catch(console.warn)
      })
    })
    return () => {
      cancelAnimationFrame(firstFrame)
      cancelAnimationFrame(secondFrame)
    }
  }, [resolvedTheme])
  return null
}
