import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { Notification } from '@/shared/api/generated/model'
import './notification-detail-scroll.css'

/** Keep the visible detail mounted until the replacement has finished rendering. */
export function ReadyNotificationPanel({
  item,
  children,
}: {
  item: Notification
  children: (item: Notification) => ReactNode
}) {
  const [visible, setVisible] = useState<Notification | null>(null)
  const pendingRef = useRef<HTMLDivElement>(null)
  const pending = visible?.id !== item.id

  useLayoutEffect(() => {
    if (!pending) return
    const element = pendingRef.current
    if (!element) return
    let frame = 0
    const check = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        if (!element.querySelector('[data-notification-detail-loading]')) setVisible(item)
      })
    }
    const observer = new MutationObserver(check)
    observer.observe(element, { subtree: true, childList: true, attributes: true })
    check()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [item, pending])

  const panels = pending && visible ? [visible, item] : [item]
  return (
    <>
      {panels.map((panel) => {
        const preparing = pending && panel.id === item.id
        return (
          <div
            key={panel.id}
            ref={preparing ? pendingRef : undefined}
            aria-hidden={preparing || undefined}
            inert={preparing || undefined}
            onScroll={(event) => {
              const element = event.currentTarget
              const scrolled = String(element.scrollTop > 1)
              if (element.dataset.scrolled !== scrolled) element.dataset.scrolled = scrolled
            }}
            className={`notification-detail-scrollport ${preparing ? 'invisible absolute inset-0 overflow-y-auto' : 'h-full overflow-y-auto'}`}
          >
            {children(panel)}
          </div>
        )
      })}
    </>
  )
}
