import * as PopoverPrimitive from '@radix-ui/react-popover'
import type { ReactNode } from 'react'
import type { useSidebarHoverPreview } from './useSidebarHoverPreview'

/** The same anchored surface and pointer bridge for chats and account previews. */
export function SidebarHoverPreview({
  controller,
  itemId,
  children,
}: {
  controller: ReturnType<typeof useSidebarHoverPreview>
  itemId: string
  children: ReactNode
}) {
  const {
    hoverVirtualAnchor,
    hoverContentRef,
    hoverContentId,
    hoverAnchorRef,
    enterHoverContent,
    endHover,
    dismissHover,
  } = controller
  return (
    <>
      <PopoverPrimitive.Anchor virtualRef={hoverVirtualAnchor} />
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          ref={hoverContentRef}
          id={hoverContentId}
          role="tooltip"
          side="right"
          align="start"
          sideOffset={2}
          collisionPadding={8}
          className="codex-session-hover"
          onOpenAutoFocus={(event) => event.preventDefault()}
          onCloseAutoFocus={(event) => event.preventDefault()}
          onPointerEnter={enterHoverContent}
          onPointerLeave={() => endHover(itemId)}
          onFocusCapture={enterHoverContent}
          onBlurCapture={(event) => {
            if (
              !event.currentTarget.contains(event.relatedTarget) &&
              !hoverAnchorRef.current?.contains(event.relatedTarget)
            )
              dismissHover()
          }}
          onInteractOutside={(event) => {
            if (hoverAnchorRef.current?.contains(event.target as Node)) event.preventDefault()
          }}
        >
          {children}
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </>
  )
}
