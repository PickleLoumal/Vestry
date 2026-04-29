import type { SVGProps } from 'react'

/** Lucide `thumbs-up` paths: closed silhouette + interior divider (stroke only). */
const THUMB_UP_BODY =
  'M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z'
const THUMB_UP_SLIT = 'M7 10v12'

/** Lucide `thumbs-down` paths (mirrored layout). */
const THUMB_DOWN_BODY =
  'M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z'
const THUMB_DOWN_SLIT = 'M17 14V2'

export function ThumbUpFilledWithSlit({ className, ...rest }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
      {...rest}
    >
      <path d={THUMB_UP_BODY} fill="currentColor" />
      <path
        d={THUMB_UP_SLIT}
        fill="none"
        className="stroke-zinc-100"
        strokeWidth={1.35}
        strokeLinecap="round"
      />
    </svg>
  )
}

export function ThumbDownFilledWithSlit({ className, ...rest }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
      {...rest}
    >
      <path d={THUMB_DOWN_BODY} fill="currentColor" />
      <path
        d={THUMB_DOWN_SLIT}
        fill="none"
        className="stroke-zinc-100"
        strokeWidth={1.35}
        strokeLinecap="round"
      />
    </svg>
  )
}
