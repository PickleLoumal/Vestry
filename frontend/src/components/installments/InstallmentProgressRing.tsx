export function InstallmentProgressRing({
  current,
  total,
}: {
  current: number
  total: number
}) {
  const radius = 5
  const circumference = 2 * Math.PI * radius
  const progress = total > 0 ? Math.min(1, Math.max(0, current / total)) : 0

  return (
    <svg
      width={14}
      height={14}
      viewBox="0 0 14 14"
      className="shrink-0 -rotate-90"
      aria-hidden
      role="presentation"
    >
      <circle cx={7} cy={7} r={radius} fill="none" strokeWidth={1.75} className="stroke-zinc-200" />
      <circle
        cx={7}
        cy={7}
        r={radius}
        fill="none"
        strokeWidth={1.75}
        strokeLinecap="round"
        className="stroke-zinc-500"
        strokeDasharray={circumference}
        strokeDashoffset={circumference * (1 - progress)}
      />
    </svg>
  )
}
