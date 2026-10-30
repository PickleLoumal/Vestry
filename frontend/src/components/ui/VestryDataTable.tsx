import { cn } from '@/lib/utils'
import { type ComponentPropsWithoutRef, useLayoutEffect, useRef } from 'react'

/** The horizontal shell cannot also be the vertical sticky scroll owner.
 * Move the original header with the outer viewport, retaining column sizing,
 * horizontal scrolling and interactive header contents in one table. */
function useChatTableStickyHeader(enabled: boolean) {
  const shellRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const shell = shellRef.current
    const table = shell?.querySelector('table')
    if (!enabled || !shell || !table) return

    let viewport = shell.parentElement
    while (viewport && !/^(auto|scroll|overlay)$/.test(getComputedStyle(viewport).overflowY)) {
      viewport = viewport.parentElement
    }
    const scrollOwner = viewport ?? window
    let frame: number | undefined
    let appliedOffset = 0
    shell.dataset.stickyScrollOwner = 'outer'

    const update = () => {
      frame = undefined
      const header = table.tHead
      if (!header) return
      const tableRect = table.getBoundingClientRect()
      const headerRect = header.getBoundingClientRect()
      const headerTop = headerRect.top - appliedOffset
      const viewportTop = viewport ? viewport.getBoundingClientRect().top + viewport.clientTop : 0
      const offset = Math.max(
        0,
        Math.min(viewportTop - headerTop, tableRect.bottom - headerTop - headerRect.height)
      )
      if (offset !== appliedOffset) {
        shell.style.setProperty('--vestry-table-header-offset', `${offset}px`)
        appliedOffset = offset
      }
    }
    const schedule = () => {
      if (frame === undefined) frame = requestAnimationFrame(update)
    }
    const observer = new ResizeObserver(schedule)
    observer.observe(table)
    observer.observe(shell)
    if (viewport) {
      observer.observe(viewport)
      // Earlier messages/disclosures can move this table without resizing it.
      if (viewport.firstElementChild) observer.observe(viewport.firstElementChild)
    }
    scrollOwner.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    update()

    return () => {
      observer.disconnect()
      scrollOwner.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
      if (frame !== undefined) cancelAnimationFrame(frame)
      delete shell.dataset.stickyScrollOwner
      shell.style.removeProperty('--vestry-table-header-offset')
    }
  }, [enabled])

  return shellRef
}

type VestryDataTableProps = ComponentPropsWithoutRef<'table'> & {
  shellClassName?: string
  stickyChatHeader?: boolean
}

/**
 * Canonical compact data table used by dense, user-facing result surfaces.
 * The shell owns the border, radius and background so consumers never stack
 * a second result card around the table.
 */
export function VestryDataTable({
  className,
  shellClassName,
  stickyChatHeader = false,
  children,
  ...props
}: VestryDataTableProps) {
  const shellRef = useChatTableStickyHeader(stickyChatHeader)
  return (
    <div
      ref={shellRef}
      className={cn(
        'vestry-data-table-shell',
        stickyChatHeader && 'vestry-chat-table-shell',
        shellClassName
      )}
    >
      <table className={cn('vestry-data-table', className)} {...props}>
        {children}
      </table>
    </div>
  )
}
