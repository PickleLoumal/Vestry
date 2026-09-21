import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  type CSSProperties,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'

export const COMMENTARY_DISCLOSURE_DURATION_SEC = 0.3
export const COMMENTARY_DISCLOSURE_EASE: [number, number, number, number] = [0.19, 1, 0.22, 1]
export const COMMENTARY_HEADER_MIN_LIFETIME_MS = 1_000
const SCROLL_FADE_THRESHOLD_PX = 1
const SCROLL_FADE_DISTANCE = '1.5rem'

type CommentaryDisclosureContentProps = {
  children: ReactNode
  innerClassName: string
  open: boolean
  scrollFade: boolean
}

type CommentaryDisclosureAnimationProps = {
  onAnimationComplete?: () => void
}

const disclosureTransition = (reduceMotion: boolean | null) =>
  reduceMotion
    ? { duration: 0 }
    : {
        duration: COMMENTARY_DISCLOSURE_DURATION_SEC,
        ease: COMMENTARY_DISCLOSURE_EASE,
      }

export function useVerticalScrollFade(scrollRef: RefObject<HTMLElement | null>, enabled = true) {
  const [edges, setEdges] = useState({ top: false, bottom: false })
  const sync = useCallback(() => {
    const container = scrollRef.current
    if (!enabled || !container) return
    const distanceFromBottom = container.scrollHeight - container.clientHeight - container.scrollTop
    const next = {
      top: container.scrollTop > SCROLL_FADE_THRESHOLD_PX,
      bottom: distanceFromBottom > SCROLL_FADE_THRESHOLD_PX,
    }
    setEdges((current) =>
      current.top === next.top && current.bottom === next.bottom ? current : next
    )
  }, [enabled, scrollRef])

  useLayoutEffect(() => {
    if (!enabled || !scrollRef.current) return
    const container = scrollRef.current
    sync()
    const observer = new ResizeObserver(sync)
    observer.observe(container)
    return () => observer.disconnect()
  }, [enabled, scrollRef, sync])

  return {
    sync,
    style: {
      '--top-fade': edges.top ? SCROLL_FADE_DISTANCE : '0px',
      '--bottom-fade': edges.bottom ? SCROLL_FADE_DISTANCE : '0px',
    } as CSSProperties,
  }
}

function CommentaryDisclosureContent({
  children,
  innerClassName,
  open,
  scrollFade,
}: CommentaryDisclosureContentProps) {
  const innerRef = useRef<HTMLDivElement>(null)
  const verticalFade = useVerticalScrollFade(innerRef, scrollFade && open)

  useLayoutEffect(() => {
    verticalFade.sync()
  })

  return (
    <div
      ref={innerRef}
      className={`${scrollFade ? 'vertical-scroll-fade-mask' : ''} ${innerClassName}`.trim()}
      data-scroll-fade-managed={scrollFade ? '' : undefined}
      onScroll={scrollFade ? verticalFade.sync : undefined}
      style={scrollFade ? verticalFade.style : undefined}
    >
      {children}
    </div>
  )
}

function PersistentCommentaryDisclosure({
  children,
  className,
  id,
  open,
  onAnimationComplete,
  reduceMotion,
}: {
  children: ReactNode
  className: string
  id?: string
  open: boolean
  reduceMotion: boolean | null
} & CommentaryDisclosureAnimationProps) {
  return (
    <motion.div
      animate={{ height: open ? 'auto' : 0, opacity: open ? 1 : 0 }}
      aria-hidden={!open}
      className={`vcw-disclosure${open ? ' is-open' : ''} ${className}`.trim()}
      id={id}
      inert={!open}
      initial={false}
      onAnimationComplete={onAnimationComplete}
      style={{ pointerEvents: open ? 'auto' : 'none' }}
      transition={disclosureTransition(reduceMotion)}
    >
      {children}
    </motion.div>
  )
}

function TransientCommentaryDisclosure({
  children,
  className,
  id,
  open,
  onAnimationComplete,
  reduceMotion,
}: {
  children: ReactNode
  className: string
  id?: string
  open: boolean
  reduceMotion: boolean | null
} & CommentaryDisclosureAnimationProps) {
  return (
    <AnimatePresence initial={false}>
      {open ? (
        <motion.div
          animate={{ height: 'auto', opacity: 1 }}
          className={`vcw-disclosure ${className}`.trim()}
          exit={{ height: 0, opacity: 0 }}
          id={id}
          initial={reduceMotion ? false : { height: 0, opacity: 0 }}
          onAnimationComplete={onAnimationComplete}
          transition={disclosureTransition(reduceMotion)}
        >
          {children}
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}

export function CommentaryDisclosure({
  children,
  className = '',
  id,
  innerClassName = '',
  open,
  onAnimationComplete,
  persistent = false,
  scrollFade = false,
}: {
  children: ReactNode
  className?: string
  id?: string
  innerClassName?: string
  open: boolean
  onAnimationComplete?: () => void
  persistent?: boolean
  scrollFade?: boolean
}) {
  const reduceMotion = useReducedMotion()
  const previousOpenRef = useRef(open)

  useLayoutEffect(() => {
    const didChange = previousOpenRef.current !== open
    previousOpenRef.current = open
    if (reduceMotion && didChange) {
      onAnimationComplete?.()
    }
  }, [onAnimationComplete, open, reduceMotion])

  const motionCompletion = reduceMotion ? undefined : onAnimationComplete
  const content = (
    <CommentaryDisclosureContent
      innerClassName={innerClassName}
      open={open}
      scrollFade={scrollFade}
    >
      {children}
    </CommentaryDisclosureContent>
  )

  if (persistent) {
    return (
      <PersistentCommentaryDisclosure
        className={className}
        id={id}
        open={open}
        onAnimationComplete={motionCompletion}
        reduceMotion={reduceMotion}
      >
        {content}
      </PersistentCommentaryDisclosure>
    )
  }

  return (
    <TransientCommentaryDisclosure
      className={className}
      id={id}
      open={open}
      onAnimationComplete={motionCompletion}
      reduceMotion={reduceMotion}
    >
      {content}
    </TransientCommentaryDisclosure>
  )
}

export function DeferredCommentaryHeader({
  children,
  identity,
  immediate = false,
}: {
  children: ReactNode
  identity: string
  immediate?: boolean
}) {
  const [displayed, setDisplayed] = useState(() => ({ children, identity }))
  const lastCommitRef = useRef(performance.now())
  const timeoutRef = useRef<number | null>(null)

  useEffect(() => {
    if (displayed.identity === identity) return undefined
    const commit = () => {
      timeoutRef.current = null
      lastCommitRef.current = performance.now()
      setDisplayed({ children, identity })
    }
    if (timeoutRef.current !== null) window.clearTimeout(timeoutRef.current)
    if (immediate) {
      commit()
      return undefined
    }
    const remaining = Math.max(
      0,
      COMMENTARY_HEADER_MIN_LIFETIME_MS - (performance.now() - lastCommitRef.current)
    )
    timeoutRef.current = window.setTimeout(commit, remaining)
    return () => {
      if (timeoutRef.current !== null) window.clearTimeout(timeoutRef.current)
    }
  }, [children, displayed.identity, identity, immediate])

  useEffect(
    () => () => {
      if (timeoutRef.current !== null) window.clearTimeout(timeoutRef.current)
    },
    []
  )

  return (
    <span className="vcw-group-summary-transition">
      {immediate || displayed.identity === identity ? children : displayed.children}
    </span>
  )
}
