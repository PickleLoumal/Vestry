import { createContext, useContext, type AnchorHTMLAttributes } from 'react'

/** The chat workspace owns navigation; source renderers only supply the URL. */
export const ChatSourceLinkContext = createContext<((url: string) => boolean) | null>(null)

export function ChatSourceLink({ href, onClick, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const openSource = useContext(ChatSourceLinkContext)
  return <a {...props} href={href} onClick={event => {
    onClick?.(event)
    if (!event.defaultPrevented && href && openSource?.(href)) event.preventDefault()
  }} />
}
