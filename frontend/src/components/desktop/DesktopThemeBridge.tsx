import { useTheme } from 'next-themes'
import { useEffect } from 'react'

/** Native menus/dialogs follow the same preference as the document. */
export function DesktopThemeBridge() {
  const { theme = 'system' } = useTheme()
  useEffect(() => {
    if (theme !== 'light' && theme !== 'dark' && theme !== 'system') return
    void window.vestryDesktop?.setThemeSource?.(theme).catch((error: unknown) => {
      console.warn('Unable to synchronize native appearance.', error)
    })
  }, [theme])
  return null
}
