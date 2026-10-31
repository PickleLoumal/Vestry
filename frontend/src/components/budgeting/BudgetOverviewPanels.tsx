import { motion, useReducedMotion, useSpring } from 'motion/react'
import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

const PANEL_SPRING = { stiffness: 320, damping: 34, mass: 0.8 }

type PanelContent = { fullHeight: number; expanded: boolean }
type PanelLayout = {
  managed: boolean
  collapsedBodyHeight: number | null
  reportContent: (content: PanelContent) => void
  invalidateLayout: () => void
}

const PanelLayoutContext = createContext<PanelLayout | null>(null)

export const useBudgetPanelLayout = () => useContext(PanelLayoutContext)

/** One animated row owns both chart growth and the summary's text viewport. */
export function BudgetOverviewPanels({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  const rowRef = useRef<HTMLDivElement>(null)
  const height = useSpring(0, PANEL_SPRING)
  const initialized = useRef(false)
  const reducedMotion = useReducedMotion()
  const [desktop, setDesktop] = useState(() => matchMedia('(min-width: 1024px)').matches)
  const [geometry, setGeometry] = useState({ baseline: 0, chrome: 0 })
  const [content, setContent] = useState<PanelContent>({ fullHeight: 0, expanded: false })
  const [layoutRevision, setLayoutRevision] = useState(0)
  const invalidateLayout = useCallback(() => setLayoutRevision((value) => value + 1), [])
  const reportContent = useCallback((next: PanelContent) => {
    setContent((previous) =>
      previous.fullHeight === next.fullHeight && previous.expanded === next.expanded
        ? previous
        : next
    )
  }, [])

  useLayoutEffect(() => {
    const media = matchMedia('(min-width: 1024px)')
    const update = () => setDesktop(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  useLayoutEffect(() => {
    const row = rowRef.current
    const history = row?.firstElementChild
    const pace = row?.lastElementChild
    if (!desktop || !row || !(history instanceof HTMLElement) || !(pace instanceof HTMLElement))
      return
    const measure = () => {
      const chart = history.querySelector('figure')
      const body = pace.querySelector('[data-budget-insight-body]')
      const footer = pace.querySelector('[data-budget-insight-footer]')
      if (!chart || !body || !footer) return
      const minimumChart = Number.parseFloat(getComputedStyle(chart).minHeight)
      if (!Number.isFinite(minimumChart)) return
      // Subtract the chart's current stretch so an expanded row never becomes
      // its own new collapsed baseline.
      const baseline =
        history.getBoundingClientRect().height - chart.getBoundingClientRect().height + minimumChart
      const chrome =
        pace.getBoundingClientRect().height -
        body.getBoundingClientRect().height -
        (Number.parseFloat(getComputedStyle(footer).marginTop) || 0)
      if (baseline <= 0 || chrome <= 0) return
      setGeometry((previous) =>
        Math.abs(previous.baseline - baseline) < 0.5 && Math.abs(previous.chrome - chrome) < 0.5
          ? previous
          : { baseline, chrome }
      )
    }
    // Height is an animation output, never a measurement trigger. Watching the
    // animated cards/chart fed Recharts' resize work back into the row owner.
    let previousWidth = row.getBoundingClientRect().width
    const observer = new ResizeObserver(([entry]) => {
      if (!entry || Math.abs(entry.contentRect.width - previousWidth) < 0.5) return
      previousWidth = entry.contentRect.width
      measure()
    })
    observer.observe(row)
    // Only intrinsic chrome may change the endpoints (wrapping, fonts, loading).
    const chromeObserver = new ResizeObserver(measure)
    row
      .querySelectorAll('[data-budget-panel-static]')
      .forEach((node) => chromeObserver.observe(node))
    measure()
    return () => {
      observer.disconnect()
      chromeObserver.disconnect()
    }
  }, [desktop, content.fullHeight, layoutRevision])

  const managed = desktop && geometry.baseline > 0
  const targetHeight = content.expanded
    ? Math.max(geometry.baseline, geometry.chrome + content.fullHeight)
    : geometry.baseline

  useLayoutEffect(() => {
    if (!managed) {
      initialized.current = false
      return
    }
    if (!initialized.current || reducedMotion) {
      height.jump(targetHeight)
      initialized.current = true
      return
    }
    height.set(targetHeight)
  }, [height, managed, reducedMotion, targetHeight])

  const layout = useMemo(
    () => ({
      managed,
      collapsedBodyHeight: managed ? Math.max(0, geometry.baseline - geometry.chrome) : null,
      reportContent,
      invalidateLayout,
    }),
    [managed, geometry.baseline, geometry.chrome, reportContent, invalidateLayout]
  )

  return (
    <PanelLayoutContext.Provider value={layout}>
      <motion.div
        ref={rowRef}
        className={`grid min-w-0 items-stretch gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)] lg:grid-rows-[minmax(0,1fr)] [&>section]:min-h-0 ${className}`}
        style={{ height: managed ? height : undefined }}
      >
        {children}
      </motion.div>
    </PanelLayoutContext.Provider>
  )
}
