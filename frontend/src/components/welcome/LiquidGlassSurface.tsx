import { useId, useLayoutEffect, useRef, useState } from 'react'
import { createLensMap } from './lens-map'

/** AppearanceSlider's SDF lens + RGB dispersion, adapted to a resizable backdrop.
 * Only the backdrop is displaced; foreground content never enters SourceGraphic.
 */
export function LiquidGlassSurface() {
  const ref = useRef<HTMLDivElement>(null)
  const id = `welcome-lens-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`
  const [lens, setLens] = useState<{ map: string; width: number; height: number }>()
  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return
    const observer = new ResizeObserver(() => {
      const width = Math.round(element.clientWidth)
      const height = Math.round(element.clientHeight)
      if (!width || !height) return
      const radius = Number.parseFloat(getComputedStyle(element).borderTopLeftRadius) || 38
      // Same distance-field algorithm, with edge depth in panel pixels, not thumb proportions.
      const half = Math.min(width, height) / 2
      const map = createLensMap(width, height, radius, {
        depth: 12 / half,
        specAngle: 45,
        // Clear pane: retain edge specular, without a broad white light pool.
        glow: 0,
        glowSpread: 1,
        glowExp: 1.5,
        edge: 0.3,
        edgeWidth: 3 / half,
        edgeExp: 1.5,
      })
      setLens({ map, width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return (
    <>
      <svg width="0" height="0" aria-hidden="true" className="siri-welcome__filters">
        {lens && (
          <filter
            id={id}
            x="-32"
            y="-32"
            width={lens.width + 64}
            height={lens.height + 64}
            filterUnits="userSpaceOnUse"
            primitiveUnits="userSpaceOnUse"
            colorInterpolationFilters="sRGB"
          >
            {/* Slightly soften only the pane's backdrop before edge refraction. */}
            <feGaussianBlur in="SourceGraphic" stdDeviation="1.5" result="softBackdrop" />
            <feFlood floodColor="rgb(128,128,128)" result="neutral" />
            <feImage
              href={lens.map}
              x="0"
              y="0"
              width={lens.width}
              height={lens.height}
              preserveAspectRatio="none"
              result="lens"
            />
            <feComposite in="lens" in2="neutral" operator="over" result="map" />
            <feDisplacementMap
              in="softBackdrop"
              in2="map"
              scale="27.702"
              xChannelSelector="R"
              yChannelSelector="G"
            />
            <feColorMatrix values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0" result="red" />
            <feDisplacementMap
              in="softBackdrop"
              in2="map"
              scale="27.351"
              xChannelSelector="R"
              yChannelSelector="G"
            />
            <feColorMatrix values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0" result="green" />
            <feDisplacementMap
              in="softBackdrop"
              in2="map"
              scale="27"
              xChannelSelector="R"
              yChannelSelector="G"
            />
            <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0" result="blue" />
            <feComposite in="red" in2="green" operator="arithmetic" k2="1" k3="1" />
            <feComposite in2="blue" operator="arithmetic" k2="1" k3="1" result="bent" />
            <feColorMatrix
              in="map"
              values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 1 0 -0.502"
              result="specular"
            />
            <feComposite in="specular" in2="bent" operator="arithmetic" k2="0.55" k3="1" />
          </filter>
        )}
      </svg>
      <div
        ref={ref}
        className="siri-welcome__glass"
        aria-hidden="true"
        style={
          lens
            ? {
                backdropFilter: `url(#${id})`,
                WebkitBackdropFilter: `url(#${id})`,
              }
            : undefined
        }
      />
    </>
  )
}
