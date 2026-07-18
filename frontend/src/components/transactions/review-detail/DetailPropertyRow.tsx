import type { ReactNode } from 'react'

/** Linear-style property row used by CSV review and Account detail sidebars. */
export function DetailPropertyRow({
  icon,
  label,
  children,
}: {
  icon: ReactNode
  label: string
  children: ReactNode
}) {
  return (
    <div className="flex min-h-9 items-center gap-1.5 rounded-md text-[13px] text-zinc-700">
      <span className="grid size-4 shrink-0 place-items-center text-zinc-400" aria-hidden>
        {icon}
      </span>
      <dt className="sr-only">{label}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  )
}
