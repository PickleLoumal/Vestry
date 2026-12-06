import { ChevronRightIcon } from '@/components/ui/Icons'
import { useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { useVerticalScrollFade } from '@/hooks/useVerticalScrollFade'
import { ToolActivityHost, ToolResultDisclosure } from './ToolActivityHost'
import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import {
  type HTMLAttributes,
  type ReactNode,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'

export const COMMENTARY_DISCLOSURE_DURATION_SEC = 0.3
export const COMMENTARY_DISCLOSURE_EASE: [number, number, number, number] = [0.19, 1, 0.22, 1]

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

function CommentaryDisclosureContent({
  children,
  innerClassName,
  open,
  scrollFade,
}: CommentaryDisclosureContentProps) {
  const present = useIsPresent()
  const innerRef = useRef<HTMLDivElement>(null)
  const verticalFade = useVerticalScrollFade(innerRef, scrollFade && open)

  useLayoutEffect(() => {
    if (scrollFade && open) verticalFade.sync()
  }, [children, open, scrollFade, verticalFade.sync])

  return (
    <div
      ref={innerRef}
      aria-hidden={!present || !open || undefined}
      inert={!present || !open || undefined}
      className={`vcw-disclosure-content ${scrollFade ? 'vertical-scroll-fade-mask' : ''} ${innerClassName}`.trim()}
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
  const [hasOpened, setHasOpened] = useState(open)
  useLayoutEffect(() => {
    if (open && !hasOpened) setHasOpened(true)
  }, [open, hasOpened])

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
      {(open || hasOpened) && children}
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

/** The question and ledger rows share one header, detail rail and transition. */
export function ActivityDisclosure({ label, heading, children, prepare, className = '', detailRail = true, ...attributes }: HTMLAttributes<HTMLDivElement> & {
  label: string; heading: ReactNode; children?: ReactNode; prepare?: () => void; detailRail?: boolean
}) {
  const id = useId()
  const host = useContext(ToolActivityHost)
  const disclosure = useCoordinatedDisclosure({autoExpanded: host.initiallyExpanded, source: 'tool-row', targetId: id, label})
  const open = host.direct || disclosure.expanded
  const headerClass = `flex max-w-full items-center gap-1.5 text-[color:var(--vcw-body)] text-left ${className}`.trim()
  if (!children) return host.direct ? null : <div {...attributes} className={headerClass}>{heading}</div>
  return <>
    {!host.direct && <button type="button" className={headerClass} aria-label={label} aria-controls={id}
      aria-expanded={disclosure.expanded} onClick={disclosure.toggle} onPointerEnter={prepare} onFocus={prepare}>
      {heading}
      <ChevronRightIcon aria-hidden="true" className={`size-3 shrink-0 ${disclosure.expanded ? 'rotate-90' : ''}`} />
    </button>}
    <ToolResultDisclosure {...attributes} id={id} open={open} finish={disclosure.finishLayoutChange}
      className={`${detailRail ? 'vcw-activity-detail-rail' : ''} ${className}`.trim()}>{children}</ToolResultDisclosure>
  </>
}
