import { preloadMenuPage } from '@/routePages'
import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { useEffect } from 'react'
import { useNavigate } from 'react-router'

/** Mounted once across authenticated app and settings routes. */
export function SettingsShortcut() {
  const navigate = useNavigate()

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.key !== ',' ||
        !(event.metaKey || event.ctrlKey) ||
        event.altKey ||
        event.shiftKey ||
        event.repeat ||
        event.isComposing
      )
        return

      event.preventDefault()
      void preloadMenuPage(SETTINGS_PAGES.profile.href).catch(() => {})
      navigate(SETTINGS_PAGES.profile.href)
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [navigate])

  return null
}
