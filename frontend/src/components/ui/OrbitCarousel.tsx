import { PauseIcon, PlayIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type CSSProperties,
  Children,
  type ReactNode,
  isValidElement,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
import { Button } from './Button'
import './orbit-carousel.css'

export interface OrbitCarouselProps {
  /** Each direct child is one card. Use stable keys when cards can change. */
  children: ReactNode
  className?: string
  style?: CSSProperties
  itemClassName?: string
  /** Styles the content surface, independently of the animated wrapper. */
  itemStyle?: CSSProperties
  /** Controlled playback intent. Environmental pauses do not change this value. */
  playing?: boolean
  defaultPlaying?: boolean
  onPlayingChange?: (playing: boolean) => void
  /** Seconds per complete revolution; must be greater than zero. */
  duration?: number
  direction?: 'clockwise' | 'counterclockwise'
  itemWidth?: number
  itemHeight?: number
  radiusX?: number
  radiusY?: number
  /** Maximum card tilt in degrees. */
  tilt?: number
  /** Maximum rear-card blur in scene pixels. */
  blur?: number
  backScale?: number
  backOpacity?: number
  /** Design coordinates; the scene fits both dimensions of its container. */
  viewBoxWidth?: number
  viewBoxHeight?: number
  pauseOnHover?: boolean
  showControls?: boolean
  /** Overlay mode blurs the scene and reveals a centered control while hover-paused. */
  controlsPlacement?: 'footer' | 'overlay'
  /** Hides and disables the card content for decorative-only usage. */
  decorative?: boolean
  label?: string
  pauseLabel?: string
  playLabel?: string
  reducedMotionLabel?: string
}

type Geometry = Pick<
  Required<OrbitCarouselProps>,
  'radiusX' | 'radiusY' | 'tilt' | 'blur' | 'backScale' | 'backOpacity'
>

function cardStyle(index: number, count: number, phase: number, geometry: Geometry): CSSProperties {
  const angle = count > 1 ? phase + (index * Math.PI * 2) / count : 0
  const side = Math.sin(angle)
  const front = Math.cos(angle)
  const depth = (front + 1) / 2
  const size = geometry.backScale + (1 - geometry.backScale) * depth
  const y = count > 1 ? front * geometry.radiusY : 0
  return {
    transform: `translate3d(${side * geometry.radiusX}px, ${y}px, 0) rotate(${-side * geometry.tilt}deg) scale(${size})`,
    opacity: geometry.backOpacity + (1 - geometry.backOpacity) * depth ** 0.85,
    filter: `blur(${geometry.blur * (1 - depth) ** 1.5}px)`,
    zIndex: 10 + Math.round(depth * 100),
  }
}

function finite(value: number, fallback: number, min = 0, max = Number.POSITIVE_INFINITY) {
  return Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback
}

/** Elliptical depth animation. It does not select, paginate, or duplicate cards. */
export function OrbitCarousel({
  children,
  className,
  style,
  itemClassName,
  itemStyle,
  playing,
  defaultPlaying = true,
  onPlayingChange,
  duration = 6.4,
  direction = 'counterclockwise',
  itemWidth = 64,
  itemHeight = 64,
  radiusX = 110,
  radiusY = 17,
  tilt = 23,
  blur = 6,
  backScale = 0.79,
  backOpacity = 0.1,
  viewBoxWidth = 600,
  viewBoxHeight = 420,
  pauseOnHover = false,
  showControls = true,
  controlsPlacement = 'footer',
  decorative = false,
  label = 'Rotating cards',
  pauseLabel = 'Pause',
  playLabel = 'Play',
  reducedMotionLabel = 'Motion reduced',
}: OrbitCarouselProps) {
  const items = useMemo(() => Children.toArray(children), [children])
  const [internalPlaying, setInternalPlaying] = useState(defaultPlaying)
  // The SSR and first hydration render agree; animation starts only after checking the preference.
  const [reducedMotion, setReducedMotion] = useState(true)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const viewportRef = useRef<HTMLDivElement>(null)
  const sceneRef = useRef<HTMLUListElement>(null)
  const phaseRef = useRef(0)
  const sceneId = useId()
  const requestedPlaying = playing ?? internalPlaying
  const shouldPlay = requestedPlaying && !reducedMotion && !(pauseOnHover && hovered) && !focused
  const width = finite(itemWidth, 64, 1)
  const height = finite(itemHeight, 64, 1)
  const seconds = finite(duration, 6.4, 0.1)
  const geometry = useMemo(
    () => ({
      radiusX: finite(radiusX, 110),
      radiusY: finite(radiusY, 17),
      tilt: finite(tilt, 23, -180, 180),
      blur: finite(blur, 6),
      backScale: finite(backScale, 0.79, 0, 1),
      backOpacity: finite(backOpacity, 0.1, 0, 1),
    }),
    [radiusX, radiusY, tilt, blur, backScale, backOpacity]
  )
  // Account for the rotated rectangle and blur when consumers supply larger geometry.
  const cardExtent = Math.hypot(width, height) + geometry.blur * 6
  const sceneWidth = Math.max(finite(viewBoxWidth, 600, 1), geometry.radiusX * 2 + cardExtent)
  const sceneHeight = Math.max(finite(viewBoxHeight, 420, 1), geometry.radiusY * 2 + cardExtent)

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const update = () => setReducedMotion(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    // Removing a focused child does not reliably dispatch blur in browsers.
    setFocused(items.length > 0 && (viewportRef.current?.contains(document.activeElement) ?? false))
  }, [items])

  useEffect(() => {
    const viewport = viewportRef.current
    const scene = sceneRef.current
    if (!viewport || !scene) return
    const cards = items.map((_, index) => scene.children[index] as HTMLElement)
    let frame: number | null = null
    let lastTime: number | null = null
    let inView = typeof IntersectionObserver === 'undefined'
    let hasSize = false
    let disposed = false

    const paint = () => {
      cards.forEach((card, index) => {
        const next = cardStyle(index, cards.length, phaseRef.current, geometry)
        card.style.transform = String(next.transform)
        card.style.opacity = String(next.opacity)
        card.style.filter = String(next.filter)
        card.style.zIndex = String(next.zIndex)
      })
    }
    const stop = () => {
      if (frame !== null) cancelAnimationFrame(frame)
      frame = null
      lastTime = null
      viewport.dataset.running = 'false'
    }
    const tick = (time: number) => {
      if (disposed) return
      if (lastTime !== null) {
        const sign = direction === 'clockwise' ? 1 : -1
        phaseRef.current =
          (phaseRef.current + ((time - lastTime) / 1000 / seconds) * Math.PI * 2 * sign) %
          (Math.PI * 2)
      }
      lastTime = time
      paint()
      frame = requestAnimationFrame(tick)
    }
    const sync = () => {
      if (disposed) return
      if (!shouldPlay || cards.length < 2 || !inView || !hasSize || document.hidden) {
        stop()
      } else if (frame === null) {
        viewport.dataset.running = 'true'
        frame = requestAnimationFrame(tick)
      }
    }
    const resize = () => {
      const scale = Math.min(viewport.clientWidth / sceneWidth, viewport.clientHeight / sceneHeight)
      scene.style.transform = `scale(${scale})`
      hasSize = scale > 0
      sync()
    }
    const resizeObserver = new ResizeObserver(resize)
    const intersectionObserver =
      typeof IntersectionObserver === 'undefined'
        ? null
        : new IntersectionObserver(([entry]) => {
            inView = entry.isIntersecting
            sync()
          })
    paint()
    resize()
    resizeObserver.observe(viewport)
    intersectionObserver?.observe(viewport)
    document.addEventListener('visibilitychange', sync)
    return () => {
      disposed = true
      stop()
      resizeObserver.disconnect()
      intersectionObserver?.disconnect()
      document.removeEventListener('visibilitychange', sync)
    }
  }, [items, geometry, shouldPlay, direction, seconds, sceneWidth, sceneHeight])

  const toggle = () => {
    const next = !requestedPlaying
    if (playing === undefined) setInternalPlaying(next)
    onPlayingChange?.(next)
  }
  const playbackLabel = reducedMotion
    ? reducedMotionLabel
    : requestedPlaying
      ? pauseLabel
      : playLabel
  const overlayActive = (pauseOnHover && hovered) || !requestedPlaying
  const playbackControl =
    showControls && items.length > 1 ? (
      <div className="orbit-carousel__controls">
        <Button
          type="button"
          variant="ghost"
          size={controlsPlacement === 'overlay' ? 'icon-lg' : 'icon-sm'}
          className="text-subtle hover:text-muted-foreground"
          aria-controls={sceneId}
          aria-label={playbackLabel}
          title={playbackLabel}
          disabled={reducedMotion}
          onClick={toggle}
        >
          <HugeiconsIcon
            icon={reducedMotion || requestedPlaying ? PauseIcon : PlayIcon}
            size={controlsPlacement === 'overlay' ? 24 : 14}
            className={controlsPlacement === 'overlay' ? 'size-6' : undefined}
            strokeWidth={1.8}
            aria-hidden
          />
        </Button>
      </div>
    ) : null

  return (
    <div
      className={['orbit-carousel', className].filter(Boolean).join(' ')}
      style={style}
      data-controls-placement={controlsPlacement}
      data-overlay-active={overlayActive || undefined}
      onPointerEnter={(event) => {
        if (event.pointerType !== 'touch') setHovered(true)
      }}
      onPointerLeave={() => setHovered(false)}
    >
      <div
        ref={viewportRef}
        className="orbit-carousel__viewport"
        style={{ aspectRatio: `${sceneWidth} / ${sceneHeight}` }}
        onFocusCapture={() => setFocused(true)}
        onBlurCapture={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false)
        }}
      >
        <ul
          id={sceneId}
          ref={sceneRef}
          className="orbit-carousel__scene"
          style={{
            width: sceneWidth,
            height: sceneHeight,
            marginLeft: -sceneWidth / 2,
            marginTop: -sceneHeight / 2,
          }}
          aria-label={decorative ? undefined : label}
          aria-hidden={decorative || undefined}
          inert={decorative || undefined}
        >
          {items.map((item, index) => (
            <li
              key={isValidElement(item) ? item.key : `text-${index}`}
              className="orbit-carousel__item"
              style={{
                width,
                height,
                marginLeft: -width / 2,
                marginTop: -height / 2,
                ...cardStyle(index, items.length, 0, geometry),
              }}
            >
              <div
                className={['orbit-carousel__surface', itemClassName].filter(Boolean).join(' ')}
                style={itemStyle}
              >
                {item}
              </div>
            </li>
          ))}
        </ul>
        {controlsPlacement === 'overlay' && playbackControl}
      </div>
      {controlsPlacement === 'footer' && playbackControl}
    </div>
  )
}
