export function InstallmentProgressRing({
  current,
  total,
  size = 14,
  radius = 5,
  strokeWidth = 1.75,
  trackClassName = 'stroke-progress-track',
  indicatorClassName = 'stroke-muted-foreground',
}: {
  current: number
  total: number
  size?: number
  radius?: number
  strokeWidth?: number
  trackClassName?: string
  indicatorClassName?: string
}) {
  const center = size / 2
  const safeRadius = Math.max(0, radius)
  const circumference = 2 * Math.PI * safeRadius
  const progress = total > 0 ? Math.min(1, Math.max(0, current / total)) : 0

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      className="shrink-0 -rotate-90"
      aria-hidden
      role="presentation"
    >
      <circle
        cx={center}
        cy={center}
        r={safeRadius}
        fill="none"
        strokeWidth={strokeWidth}
        className={trackClassName}
      />
      <circle
        cx={center}
        cy={center}
        r={safeRadius}
        fill="none"
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        className={indicatorClassName}
        strokeDasharray={circumference}
        strokeDashoffset={circumference * (1 - progress)}
      />
    </svg>
  )
}
