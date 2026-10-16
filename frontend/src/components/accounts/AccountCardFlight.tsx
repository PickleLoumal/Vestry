import type { AccountResponse } from '@/shared/api'
import { motion, useReducedMotion } from 'motion/react'
import { type RefObject, useCallback, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AccountCardFace } from './AccountCardFace'
import { CARD_DETAIL_ENTER, type AccountCardOrigin } from './accountCardMotion'
import './account-card-interactive.css'

type CardFlight = { origin: AccountCardOrigin; target: DOMRect }

export function useAccountCardFlight(
  origin: AccountCardOrigin | null | undefined,
  targetRef: RefObject<HTMLDivElement | null>,
  entryKey: unknown
) {
  const reduced = useReducedMotion()
  const enteredKey = useRef<unknown>(null)
  const [flight, setFlight] = useState<CardFlight | null>(null)
  const finish = useCallback(() => setFlight(null), [])

  useLayoutEffect(() => {
    if (!origin || enteredKey.current === entryKey) return
    enteredKey.current = entryKey
    const target = targetRef.current?.getBoundingClientRect()
    if (reduced || !target?.width || !target.height) return
    setFlight({ origin, target })
  }, [entryKey, origin, reduced, targetRef])

  useLayoutEffect(() => {
    if (!flight) return
    window.addEventListener('resize', finish)
    window.addEventListener('scroll', finish, true)
    return () => {
      window.removeEventListener('resize', finish)
      window.removeEventListener('scroll', finish, true)
    }
  }, [flight, finish])

  return { flight, finish }
}

/** One shared thumbnail-to-card flight for page navigation and Quick View. */
export function AccountCardFlight({
  account,
  flight,
  onComplete,
  artworkOnly = false,
  faceClassName = '',
}: {
  account: AccountResponse
  flight: CardFlight
  onComplete: () => void
  artworkOnly?: boolean
  faceClassName?: string
}) {
  const faceClass = `${faceClassName} h-full w-full`
  return createPortal(
    <motion.div
      aria-hidden
      className="pointer-events-none fixed left-0 top-0 z-[100]"
      style={{
        width: flight.target.width,
        height: flight.target.height,
        transformOrigin: '0 0',
        perspective: 1200,
      }}
      initial={{
        x: flight.origin.left,
        y: flight.origin.top,
        scaleX: flight.origin.width / flight.target.width,
        scaleY: flight.origin.height / flight.target.height,
      }}
      animate={{ x: flight.target.left, y: flight.target.top, scaleX: 1, scaleY: 1 }}
      transition={CARD_DETAIL_ENTER}
    >
      <motion.div
        className="account-card-drawer-3d"
        initial={{ rotateY: -360 }}
        animate={{ rotateY: 0 }}
        transition={CARD_DETAIL_ENTER}
        onAnimationComplete={onComplete}
      >
        <div className="account-card-drawer-side" inert>
          <AccountCardFace account={account} surface="vestry" className={faceClass} artworkOnly={artworkOnly} animateBalance={false} />
        </div>
        <div className="account-card-drawer-side account-card-drawer-back" inert>
          <AccountCardFace account={account} surface="vestry" side="back" className={faceClass} artworkOnly={artworkOnly} />
        </div>
      </motion.div>
    </motion.div>,
    document.body
  )
}
