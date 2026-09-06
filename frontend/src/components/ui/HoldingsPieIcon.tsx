import type { SVGProps } from 'react'

/** Actual utilization, retaining the reference ring and inset-sector whitespace.
 * Only the drawing is bounded to 0–100%; the caller retains the actual label.
 */
export function HoldingsPieIcon({
  percent,
  ...props
}: SVGProps<SVGSVGElement> & { percent: number }) {
  const fraction = Math.min(1, Math.max(0, percent / 100))
  const angle = fraction * Math.PI * 2
  const x = (8 + 4.75 * Math.sin(angle)).toFixed(4)
  const y = (8 - 4.75 * Math.cos(angle)).toFixed(4)
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 16 16"
      fill="currentColor"
      aria-hidden="true"
      {...props}
    >
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />
      {fraction >= 1 ? (
        <circle cx="8" cy="8" r="4.75" fill="currentColor" />
      ) : fraction > 0 ? (
        <path
          fill="currentColor"
          d={`M8 8V3.25A4.75 4.75 0 ${fraction > 0.5 ? 1 : 0} 1 ${x} ${y}Z`}
        />
      ) : null}
    </svg>
  )
}
