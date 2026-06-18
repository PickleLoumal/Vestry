import { useEffect, useState } from 'react'

const NAV_HEIGHT = 62

/**
 * True when a `[data-landing-nav-theme="dark"]` section sits behind the fixed
 * landing nav strip (top 62px of the viewport).
 */
export function useLandingNavOverDark() {
  const [overDark, setOverDark] = useState(false)

  useEffect(() => {
    const darkSections = document.querySelectorAll('[data-landing-nav-theme="dark"]')
    if (darkSections.length === 0) return

    let observer: IntersectionObserver | null = null

    const createObserver = () => {
      observer?.disconnect()
      observer = new IntersectionObserver(
        (entries) => {
          setOverDark(entries.some((entry) => entry.isIntersecting))
        },
        {
          rootMargin: `-${NAV_HEIGHT}px 0px ${NAV_HEIGHT - window.innerHeight}px 0px`,
        }
      )
      darkSections.forEach((section) => observer?.observe(section))
    }

    createObserver()
    window.addEventListener('resize', createObserver)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', createObserver)
    }
  }, [])

  return overDark
}
