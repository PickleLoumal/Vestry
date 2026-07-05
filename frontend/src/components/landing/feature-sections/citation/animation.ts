import { gsap } from 'gsap'

function citationAdvantageTransitionClamp(value: number, min = 0, max = 1) {
  return Math.min(max, Math.max(min, value))
}

function citationAdvantageTransitionMapRange(
  inMin: number,
  inMax: number,
  value: number,
  outMin: number,
  outMax: number,
  clampValue = true
) {
  const normalized = (value - inMin) / (inMax - inMin)
  const mapped = outMin + normalized * (outMax - outMin)
  return clampValue
    ? citationAdvantageTransitionClamp(mapped, Math.min(outMin, outMax), Math.max(outMin, outMax))
    : mapped
}

function getCitationAdvantageEarlyExitProgress(element: HTMLElement) {
  const rect = element.getBoundingClientRect()
  const start = window.innerHeight * 0.86
  return citationAdvantageTransitionClamp((start - rect.top) / (rect.height + start))
}

export function setupCitationAdvantageTransitionAnimation(
  root: HTMLElement,
  reduceMotion: boolean
): () => void {
  const trigger = root.querySelector<HTMLElement>('.landing-advantage-transition-trigger')
  const content = root.querySelector<HTMLElement>('.landing-advantage-transition-content')

  if (!trigger || !content) {
    return () => {}
  }

  const viewportQuery = window.matchMedia('(max-width: 767px)')
  gsap.set(content, { scale: 1, yPercent: 0, transformOrigin: 'center center' })

  if (reduceMotion) {
    gsap.set(content, { clearProps: 'transform' })
    return () => {
      gsap.set(content, { clearProps: 'transform' })
    }
  }

  let animationFrame = 0
  let disposed = false

  const update = () => {
    const isMobile = viewportQuery.matches
    const progress = getCitationAdvantageEarlyExitProgress(trigger)
    const y = citationAdvantageTransitionMapRange(0, 1, progress, 0, 56)
    const scale = isMobile ? 1 : citationAdvantageTransitionMapRange(0, 1, progress, 1, 0.76)
    content.style.transform = `translate3d(0, ${y}%, 0) scale(${scale})`
  }

  const raf = () => {
    if (disposed) return
    update()
    animationFrame = window.requestAnimationFrame(raf)
  }

  window.addEventListener('resize', update)
  window.addEventListener('scroll', update, { passive: true })
  update()
  animationFrame = window.requestAnimationFrame(raf)

  return () => {
    disposed = true
    window.cancelAnimationFrame(animationFrame)
    window.removeEventListener('resize', update)
    window.removeEventListener('scroll', update)
    gsap.set(content, { clearProps: 'transform' })
  }
}
