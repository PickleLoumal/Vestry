import { useId } from 'react'

export interface StatementStatusIconProps {
  progressPercent: number
  status?: string
  isDone?: boolean
  size?: number
  radius?: number
  strokeWidth?: number
  ringGap?: number
  progressColorClassName?: string
  trackColorClassName?: string
  doneColorClassName?: string
  checkColorClassName?: string
  checkStrokeWidth?: number
  checkShortArmLength?: number
  checkLongArmLength?: number
  badgeSize?: number
  badgeIconSize?: number
  badgeOffsetX?: number
  badgeOffsetY?: number
  badgeMaskHardStop?: number
}

export function StatementStatusIcon({
  progressPercent,
  status,
  isDone = false,
  size = 19,
  radius = 7,
  strokeWidth = 1.5,
  ringGap = 2.8,
  progressColorClassName = 'text-indigo-ink',
  trackColorClassName = 'text-disabled',
  doneColorClassName = 'text-emerald-400',
  checkColorClassName = 'text-secondary-text',
  checkStrokeWidth = 3.7,
  checkShortArmLength = 6,
  checkLongArmLength = 11.6,
  badgeSize,
  badgeIconSize,
  badgeOffsetX = 3.5,
  badgeOffsetY = 2.5,
  badgeMaskHardStop = 0.72,
}: StatementStatusIconProps) {
  const maskId = useId()
  const isPaid = status === 'paid' || isDone
  const usesDashedTrack = status === 'open' || status === 'pending'
  const progress = Math.max(0, Math.min(1, progressPercent / 100))
  const circumference = 2 * Math.PI * radius
  const hasProgress = progress > 0.001
  const gap = hasProgress ? Math.max(0, Math.min(ringGap, circumference / 3)) : 0
  const drawable = Math.max(0, circumference - gap * 2)
  const progressLength = drawable * progress
  const trackLength = drawable - progressLength
  const hiddenLength = circumference + 1
  const center = size / 2
  const resolvedBadgeSize = badgeSize ?? 14
  const resolvedBadgeIconSize = badgeIconSize ?? 12
  const resolvedBadgeMaskHardStop = Math.max(0, Math.min(1, badgeMaskHardStop))
  const badgeCenter = size - resolvedBadgeSize / 2 - 1
  const badgeCenterX = badgeCenter + badgeOffsetX
  const badgeCenterY = badgeCenter + badgeOffsetY
  const badgeOverlayStyle = {
    left: badgeCenterX,
    top: badgeCenterY,
    transform: 'translate(-50%, -50%)',
  }
  const checkJointX = 8.6
  const checkJointY = 15.2
  const checkAngle = Math.SQRT1_2
  const checkStartX = checkJointX - checkShortArmLength * checkAngle
  const checkStartY = checkJointY - checkShortArmLength * checkAngle
  const checkEndX = checkJointX + checkLongArmLength * checkAngle
  const checkEndY = checkJointY - checkLongArmLength * checkAngle

  if (isPaid) {
    return (
      <span
        className="relative inline-flex shrink-0"
        style={{ width: size, height: size }}
        aria-hidden
      >
        <svg
          width={size}
          height={size}
          viewBox={`0 0 ${size} ${size}`}
          fill="none"
          aria-hidden="true"
        >
          <defs>
            <radialGradient id={`${maskId}-fade`}>
              <stop offset={`${resolvedBadgeMaskHardStop * 100}%`} stopColor="black" />
              <stop offset="100%" stopColor="white" />
            </radialGradient>
            <mask id={maskId}>
              <rect width={size} height={size} fill="white" />
              <rect
                x={badgeCenterX - resolvedBadgeSize / 2}
                y={badgeCenterY - resolvedBadgeSize / 2}
                width={resolvedBadgeSize}
                height={resolvedBadgeSize}
                fill={`url(#${maskId}-fade)`}
              />
            </mask>
          </defs>
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke="currentColor"
            strokeWidth={strokeWidth}
            className={doneColorClassName}
            mask={`url(#${maskId})`}
          />
        </svg>
        <span className="absolute flex items-center justify-center" style={badgeOverlayStyle}>
          <svg
            width={resolvedBadgeIconSize}
            height={resolvedBadgeIconSize}
            viewBox="0 0 24 24"
            fill="none"
            aria-hidden="true"
          >
            <path
              d={`M${checkStartX} ${checkStartY}L${checkJointX} ${checkJointY}L${checkEndX} ${checkEndY}`}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={checkStrokeWidth}
              className={checkColorClassName}
            />
          </svg>
        </span>
      </span>
    )
  }

  return (
    <span
      className="relative inline-flex shrink-0"
      style={{ width: size, height: size }}
      aria-hidden
    >
      <svg
        className="-rotate-90"
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        fill="none"
        aria-hidden="true"
      >
        {usesDashedTrack ? (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke="currentColor"
            strokeWidth={strokeWidth}
            strokeDasharray="1.6 3"
            strokeLinecap="round"
            className={trackColorClassName}
          />
        ) : !hasProgress ? (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke="currentColor"
            strokeWidth={strokeWidth}
            className={trackColorClassName}
          />
        ) : trackLength > 0.01 ? (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke="currentColor"
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={`${trackLength} ${hiddenLength}`}
            strokeDashoffset={-(progressLength + gap)}
            className={trackColorClassName}
          />
        ) : null}
        {progressLength > 0.01 ? (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke="currentColor"
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={`${progressLength} ${hiddenLength}`}
            className={progressColorClassName}
          />
        ) : null}
      </svg>
    </span>
  )
}
