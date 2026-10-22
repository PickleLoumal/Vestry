import type { ReactNode } from 'react'

/** Page-title typography shared by Memory and settings. */
export function WorkspacePageTitle({ children }: { children: ReactNode }) {
  return <h1 className="text-2xl font-medium tracking-[calc(-0.03em+var(--vestry-font-tracking-adjustment,0em))]">{children}</h1>
}
