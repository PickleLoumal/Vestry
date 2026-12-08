import { cn } from '@/lib/utils'
import { type ComponentPropsWithoutRef, useLayoutEffect, useRef } from 'react'

/** The shell's view timeline follows the outer vertical scrollport even though
 * the shell itself owns horizontal overflow. Only layout dimensions belong in
 * JS: the browser owns every scroll-linked transform, including table exit. */
function useChatTableStickyHeader(enabled: boolean) {
  const shellRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const shell = shellRef.current
    const table = shell?.querySelector('table')
    if (!enabled || !shell || !table) return

    let observedHeader: HTMLTableSectionElement | null = null
    const update = () => {
      const header = table.tHead
      if (header !== observedHeader) {
        if (observedHeader) observer.unobserve(observedHeader)
        if (header) observer.observe(header)
        observedHeader = header
      }
      if (!header) return
      const tableRect = table.getBoundingClientRect()
      // The positioned table is the header's offset parent. Reading offsetTop
      // excludes the animation transform, so sizing cannot feed back on itself.
      const start = tableRect.top - shell.getBoundingClientRect().top + header.offsetTop
      const travel = Math.max(
        0,
        tableRect.height - header.offsetTop - header.getBoundingClientRect().height
      )
      shell.style.setProperty('--vestry-table-pin-start', `${start}px`)
      shell.style.setProperty('--vestry-table-pin-end', `${start + travel}px`)
      shell.style.setProperty('--vestry-table-pin-travel', `${travel}px`)
    }
    const observer = new ResizeObserver(update)
    observer.observe(table)
    observer.observe(shell)
    update()

    return () => {
      observer.disconnect()
      shell.style.removeProperty('--vestry-table-pin-start')
      shell.style.removeProperty('--vestry-table-pin-end')
      shell.style.removeProperty('--vestry-table-pin-travel')
    }
  }, [enabled])

  return shellRef
}

type VestryDataTableProps = ComponentPropsWithoutRef<'table'> & {
  shellClassName?: string
  activity?: boolean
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
  activity = false,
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
        activity && 'max-h-80 overflow-auto',
        stickyChatHeader && 'vestry-chat-table-shell',
        shellClassName
      )}
    >
      <table className={cn('vestry-data-table', activity && 'vestry-answer-table', className)} {...props}>
        {children}
      </table>
    </div>
  )
}
