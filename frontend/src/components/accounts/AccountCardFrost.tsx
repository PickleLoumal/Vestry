import cardFrost from '@/assets/textures/vestry-card-frost.png'
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from 'motion/react'
import { useEffect } from 'react'

// Source-restored reveal geometry and timing from AccountDrawerContent.
// Unbranded imagegen frost texture; screen blending preserves the live card underneath.
const PATCHES = [
  { x: 30, y: 30, r: 58 },
  { x: 73, y: 24, r: 48 },
  { x: 82, y: 66, r: 62 },
  { x: 42, y: 82, r: 66 },
  { x: 15, y: 58, r: 46 },
]

export function AccountCardFrost({ archived }: { archived: boolean }) {
  const reduced = useReducedMotion()
  const progress = useMotionValue(Number(archived))
  useEffect(() => {
    const animation = animate(progress, Number(archived), {
      duration: reduced ? 0 : archived ? 1.8 : 0.9,
      ease: archived ? [0.33, 1, 0.68, 1] : [0.16, 1, 0.3, 1],
    })
    return () => animation.stop()
  }, [archived, reduced, progress])
  const mask = useTransform(progress, (value) => {
    const radius = 135 - value * 175
    return [
      `radial-gradient(circle at 50% 50%, transparent ${radius}%, #000 ${radius + 28}%)`,
      ...PATCHES.map((patch) => {
        const size = value * patch.r
        return `radial-gradient(${size}% ${size * 1.15}% at ${patch.x}% ${patch.y}%, #000 55%, transparent 100%)`
      }),
    ].join(', ')
  })
  return (
    <motion.img
      src={cardFrost}
      alt=""
      draggable={false}
      aria-hidden="true"
      data-card-frozen={archived}
      className="account-card-frost"
      style={{ maskImage: mask, WebkitMaskImage: mask }}
    />
  )
}
