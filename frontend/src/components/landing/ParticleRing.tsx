import { useEffect, useRef } from 'react'

/**
 * Ramp Intelligence-style hero signature: a slow, breathing ring of thousands
 * of small dots drawn on a full-bleed canvas. Zinc-blue, low alpha — reads as
 * atmosphere, not decoration. Static single frame under reduced motion.
 */

interface Dot {
  baseAngle: number
  baseRadius: number
  drift: number
  driftSpeed: number
  size: number
  alpha: number
  wobble: number
}

const DOT_COUNT = 2200
const TWO_PI = Math.PI * 2

/** Gaussian-ish sample via central limit — clusters dots around the ring band. */
function gauss(rand: () => number) {
  return (rand() + rand() + rand() + rand() - 2) / 2
}

export function ParticleRing({ className }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

    let raf = 0
    let width = 0
    let height = 0
    let dpr = 1

    const dots: Dot[] = Array.from({ length: DOT_COUNT }, () => ({
      baseAngle: Math.random() * TWO_PI,
      // Band centered on r=1 (normalized), gaussian spread inward/outward.
      baseRadius: 1 + gauss(Math.random) * 0.16,
      drift: Math.random() * TWO_PI,
      driftSpeed: 0.2 + Math.random() * 0.6,
      size: 0.6 + Math.random() ** 2 * 1.5,
      alpha: 0.12 + Math.random() * 0.45,
      wobble: 2 + Math.random() * 9,
    }))

    const resize = () => {
      const rect = canvas.getBoundingClientRect()
      dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = rect.width
      height = rect.height
      canvas.width = Math.round(width * dpr)
      canvas.height = Math.round(height * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }

    const draw = (t: number) => {
      ctx.clearRect(0, 0, width, height)
      const cx = width / 2
      const cy = height * 0.52
      // Ring sized so the headline sits inside the void.
      const ringR = Math.min(width, height) * 0.46
      const rotation = t * 0.0000225 // one revolution ≈ 4.5 min — barely perceptible

      for (const d of dots) {
        const wob = Math.sin(t * 0.0004 * d.driftSpeed + d.drift) * d.wobble
        const angle = d.baseAngle + rotation
        const r = d.baseRadius * ringR + wob
        const x = cx + Math.cos(angle) * r
        const y = cy + Math.sin(angle) * r * 0.94 // slight vertical squash
        const twinkle = 0.75 + 0.25 * Math.sin(t * 0.0011 * d.driftSpeed + d.drift * 3)
        ctx.globalAlpha = d.alpha * twinkle
        ctx.fillStyle = '#5e6b8d'
        ctx.beginPath()
        ctx.arc(x, y, d.size, 0, TWO_PI)
        ctx.fill()
      }
      ctx.globalAlpha = 1
    }

    const loop = (t: number) => {
      draw(t)
      raf = requestAnimationFrame(loop)
    }

    resize()
    if (reduceMotion) {
      draw(0)
    } else {
      raf = requestAnimationFrame(loop)
    }

    const onResize = () => {
      resize()
      if (reduceMotion) draw(0)
    }
    window.addEventListener('resize', onResize)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('resize', onResize)
    }
  }, [])

  return <canvas ref={canvasRef} className={className} aria-hidden />
}
