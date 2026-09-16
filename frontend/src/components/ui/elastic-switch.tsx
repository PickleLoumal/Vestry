import './elastic-switch.css'
import { animate, motion, useMotionValue, useReducedMotion } from 'motion/react'
import { useEffect, useRef } from 'react'

// Recovered LockSwitch geometry and keyframes from AccountDrawerContent.jsx.
const TRAVEL = 18
const DURATION = 0.69
const elasticEaseOut = (value: number) =>
  value === 0 || value === 1
    ? value
    : 2 ** (-10 * value) * Math.sin((value - 0.125) * 4 * Math.PI) + 1

export function ElasticSwitch({
  checked,
  id,
  ariaLabel,
  pending = false,
  disabled = false,
  onChange,
}: {
  checked: boolean
  id?: string
  ariaLabel: string
  pending?: boolean
  disabled?: boolean
  onChange: (checked: boolean) => void
}) {
  const reduced = useReducedMotion()
  const thumbX = useMotionValue(checked ? TRAVEL : 0)
  const thumbScaleX = useMotionValue(1)
  const thumb = useRef<HTMLSpanElement>(null)
  const previous = useRef(checked)
  const animating = useRef(false)
  const hoverAnimation = useRef<ReturnType<typeof animate> | null>(null)

  useEffect(() => {
    if (previous.current === checked) return
    previous.current = checked
    hoverAnimation.current?.stop()
    const target = checked ? TRAVEL : 0
    if (reduced) {
      thumbX.set(target)
      thumbScaleX.set(1)
      return
    }
    if (thumb.current)
      thumb.current.style.transformOrigin = checked ? 'left center' : 'right center'
    animating.current = true
    const start = thumbX.get()
    const travel = animate(thumbX, [start, start + (target - start) * 0.5, target], {
      duration: 0.24,
      times: [0, 0.5, 1],
      ease: 'easeOut',
    })
    const squash = animate(thumbScaleX, [thumbScaleX.get(), 1.5, 0.9, 1], {
      duration: DURATION,
      times: [0, 0.12 / DURATION, 0.24 / DURATION, 1],
      ease: ['easeOut', 'easeOut', elasticEaseOut],
      onComplete: () => {
        animating.current = false
      },
    })
    return () => {
      travel.stop()
      squash.stop()
      animating.current = false
    }
  }, [checked, reduced, thumbX, thumbScaleX])
  useEffect(() => () => hoverAnimation.current?.stop(), [])

  return (
    <button
      type="button"
      role="switch"
      id={id}
      aria-label={ariaLabel}
      aria-checked={checked}
      aria-busy={pending}
      disabled={disabled || pending}
      className="vestry-elastic-switch"
      onClick={() => onChange(!checked)}
      onMouseEnter={() => {
        if (disabled || pending || reduced || animating.current) return
        if (thumb.current)
          thumb.current.style.transformOrigin = checked ? 'right center' : 'left center'
        hoverAnimation.current?.stop()
        hoverAnimation.current = animate(thumbScaleX, 1.12, { duration: 0.15 })
      }}
      onMouseLeave={() => {
        if (reduced || animating.current) return
        hoverAnimation.current?.stop()
        hoverAnimation.current = animate(thumbScaleX, 1, { duration: 0.15 })
      }}
    >
      <motion.span ref={thumb} style={{ x: thumbX, scaleX: thumbScaleX }} />
    </button>
  )
}
