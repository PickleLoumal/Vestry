import { useEffect, useState } from 'react'

const NAV_HEIGHT = 62

/**
 * True when a `[data-landing-nav-theme="dark"]` section sits behind the fixed
 * landing nav strip (top 62px of the viewport).
 */
export function useLandingNavOverDark() {
  const [overDark, setOverDark] = useState(true)

  useEffect(() => {
    let frame: number | null = null

    const sync = () => {
      const darkSections = document.querySelectorAll('[data-landing-nav-theme="dark"]')
      if (darkSections.length === 0) {
        setOverDark(window.scrollY < window.innerHeight)
        return
      }

      const overDarkSection = Array.from(darkSections).some((section) => {
        const rect = section.getBoundingClientRect()
        return rect.top <= NAV_HEIGHT && rect.bottom >= 0
      })
      setOverDark(overDarkSection)
    }

    sync()
    frame = window.requestAnimationFrame(sync)
    window.addEventListener('scroll', sync, { passive: true })
    window.addEventListener('resize', sync)
    return () => {
      if (frame !== null) {
        window.cancelAnimationFrame(frame)
      }
      window.removeEventListener('scroll', sync)
      window.removeEventListener('resize', sync)
    }
  }, [])

  return overDark
}
