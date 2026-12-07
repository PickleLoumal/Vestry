import { createContext, useContext, type AnchorHTMLAttributes } from 'react'

import type { ChatFileAttachment } from './chatTurnQueue'

/** The chat workspace owns navigation; source renderers only supply the URL. */
export const ChatSourceLinkContext = createContext<((url: string, attachment?: ChatFileAttachment) => boolean) | null>(null)

export function ChatSourceLink({ href, onClick, attachment, ...props }: AnchorHTMLAttributes<HTMLAnchorElement> & { attachment?: ChatFileAttachment }) {
  const openSource = useContext(ChatSourceLinkContext)
  return <a {...props} href={href} onClick={event => {
    onClick?.(event)
    if (!event.defaultPrevented && href && openSource?.(href, attachment)) event.preventDefault()
  }} />
}
