import { type RefObject, useLayoutEffect, useMemo, useState } from 'react'
import { budgetPaceRulerGeometry } from './budgetPaceRulerGeometry'

export function useBudgetPaceRulerGeometry(
  ref: RefObject<HTMLDivElement | null>,
  enabled: boolean,
  ratio: number,
  projectedRatio?: number | null
) {
  const [box, setBox] = useState({ width: 0, dpr: 1, left: 0 })
  useLayoutEffect(() => {
    const element = ref.current
    if (!enabled || !element) return
    const measure = () => {
      const bounds = element.getBoundingClientRect()
      const next = { width: bounds.width, left: bounds.left, dpr: window.devicePixelRatio || 1 }
      setBox((current) =>
        current.width === next.width && current.left === next.left && current.dpr === next.dpr
          ? current
          : next
      )
    }
    let resolution: MediaQueryList | undefined
    const watchResolution = () => {
      resolution?.removeEventListener('change', watchResolution)
      measure()
      resolution = window.matchMedia?.(`(resolution: ${window.devicePixelRatio || 1}dppx)`)
      resolution?.addEventListener('change', watchResolution)
    }
    watchResolution()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    try {
      observer?.observe(element, { box: 'device-pixel-content-box' })
    } catch {
      observer?.observe(element)
    }
    window.addEventListener('resize', measure)
    return () => {
      observer?.disconnect()
      resolution?.removeEventListener('change', watchResolution)
      window.removeEventListener('resize', measure)
    }
  }, [enabled, ref])
  return useMemo(
    () => budgetPaceRulerGeometry(box.width, box.dpr, box.left, ratio, projectedRatio),
    [box, ratio, projectedRatio]
  )
}
