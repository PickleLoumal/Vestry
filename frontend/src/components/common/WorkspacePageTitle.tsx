import type { ReactNode } from 'react'

/** Page-title typography shared by Memory and settings. */
export function WorkspacePageTitle({ children }: { children: ReactNode }) {
  return <h1 className="text-2xl font-medium tracking-[-0.03em]">{children}</h1>
}
