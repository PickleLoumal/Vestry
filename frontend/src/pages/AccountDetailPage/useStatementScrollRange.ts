import { useCallback, useRef, useState } from 'react'

/** Keep the page's current offset valid when content below a toggle disappears. */
export function useStatementScrollRange(scope: string) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [reservation, setReservation] = useState({ scope, height: 0 })

  const preserveScrollRange = useCallback(() => {
    const scroll = scrollRef.current
    if (!scroll) return
    // Set this in the same React commit as the collapse, before layout can clamp
    // scrollTop. Only reserve the viewport's bottom, not the expanded page height.
    const height = scroll.scrollTop > 0 ? Math.ceil(scroll.scrollTop + scroll.clientHeight) : 0
    setReservation({ scope, height })
  }, [scope])

  const releaseUnusedScrollRange = useCallback(() => {
    const scroll = scrollRef.current
    if (!scroll) return
    const height = scroll.scrollTop > 0 ? Math.ceil(scroll.scrollTop + scroll.clientHeight) : 0
    setReservation((current) => {
      if (current.scope !== scope || current.height <= height) return current
      // Scrolling upward releases only space already below the viewport.
      // Scrolling downward never grows the reservation or creates an endless tail.
      return { scope, height }
    })
  }, [scope])

  return {
    scrollRef,
    minHeight: reservation.scope === scope && reservation.height > 0 ? reservation.height : undefined,
    preserveScrollRange,
    releaseUnusedScrollRange,
  }
}
