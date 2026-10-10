import type { AccountResponse } from '@/shared/api'
import {
  animate,
  motion,
  useMotionTemplate,
  useMotionValue,
  useReducedMotion,
  useSpring,
  useTransform,
} from 'motion/react'
import { type MouseEvent, useEffect, useRef } from 'react'
import { AccountCardFace } from './AccountCardFace'
import { AccountCardFlight, useAccountCardFlight } from './AccountCardFlight'
import { CARD_FLIP_CLOSE, CARD_FLIP_OPEN, type AccountCardOrigin } from './accountCardMotion'
import './account-card-dialog.css'

/** Shared card interaction from the account details dialog. */
export function AccountCardInteractive({
  account,
  expanded,
  onExpandedChange,
  artId,
  frozen,
  animateBalance,
  entryOrigin,
  artworkOnly = false,
  className = '',
  faceClassName = '',
  onOpenDetails,
}: {
  account: AccountResponse
  expanded: boolean
  onExpandedChange: (expanded: boolean) => void
  artId?: string | null
  frozen?: boolean
  animateBalance?: boolean
  entryOrigin?: AccountCardOrigin
  artworkOnly?: boolean
  className?: string
  faceClassName?: string
  onOpenDetails?: () => void
}) {
  const reduced = useReducedMotion()
  const faceRef = useRef<HTMLDivElement>(null)
  const { flight, finish } = useAccountCardFlight(entryOrigin, faceRef, entryOrigin)
  const pending = useRef<(() => void) | undefined>(undefined)
  useEffect(() => () => pending.current?.(), [])
  // A regular MotionValue prevents Motion's automatic, persistent will-change
  // promotion. Let Chromium reraster these small card layers during scaling.
  const rasterHint = useMotionValue('auto')
  const hoverX = useSpring(0, { stiffness: 150, damping: 20 })
  const hoverY = useSpring(0, { stiffness: 150, damping: 20 })
  const clickX = useMotionValue(0)
  const clickY = useMotionValue(0)
  const rotateX = useTransform(() => hoverX.get() + clickX.get())
  const rotateY = useTransform(() => hoverY.get() + clickY.get())
  const lightX = useTransform(rotateY, (v) => 50 - v * 5)
  const lightY = useTransform(rotateX, (v) => 50 + v * 5)
  const reverseLightX = useTransform(lightX, (v) => 100 - v)
  const lightOpacity = useTransform(() => Math.min(Math.hypot(rotateX.get(), rotateY.get()) / 5, 1))
  const frontLight = useMotionTemplate`radial-gradient(130% 130% at ${lightX}% ${lightY}%, rgba(255,255,255,0.1), rgba(255,255,255,0) 55%)`
  const backLight = useMotionTemplate`radial-gradient(200% 200% at ${reverseLightX}% ${lightY}%, rgba(255,255,255,0.05), rgba(255,255,255,0) 75%)`
  const resetTilt = () => {
    hoverX.set(0)
    hoverY.set(0)
  }
  const position = (event: MouseEvent<HTMLElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    return {
      x: rect.width ? ((event.clientX - rect.left) / rect.width - 0.5) * 2 : 0,
      y: rect.height ? ((event.clientY - rect.top) / rect.height - 0.5) * 2 : 0,
    }
  }
  const flip = (event?: MouseEvent<HTMLElement>) => {
    pending.current?.()
    resetTilt()
    if (reduced || !event || event.detail === 0) {
      clickX.set(0)
      clickY.set(0)
      onExpandedChange(!expanded)
      return
    }
    const { x, y } = position(event)
    const pressX = animate(clickX, -y * 9, { duration: 0.05, ease: 'easeOut' })
    const pressY = animate(clickY, x * 9, { duration: 0.05, ease: 'easeOut' })
    let cancelled = false
    pending.current = () => {
      cancelled = true
      pressX.stop()
      pressY.stop()
    }
    void pressY.then(() => {
      if (cancelled) return
      onExpandedChange(!expanded)
      const spring = { type: 'spring', stiffness: 520, damping: 22 } as const
      const releaseX = animate(clickX, 0, spring)
      const releaseY = animate(clickY, 0, spring)
      pending.current = () => {
        releaseX.stop()
        releaseY.stop()
      }
    })
  }

  return (
    <div className="flex justify-center">
      <motion.div
        className={`account-card-drawer-flip ${className}`}
        style={{ willChange: rasterHint, visibility: flight ? 'hidden' : undefined }}
        data-card-expanded={expanded}
        initial={false}
        whileHover={reduced || expanded ? undefined : { scale: 1.02 }}
        onMouseMove={(event) => {
          if (reduced) return
          const { x, y } = position(event)
          hoverY.set(x * (expanded ? 4 : 5))
          hoverX.set(-y * (expanded ? 4 : 5))
        }}
        onMouseLeave={resetTilt}
      >
        <button
          type="button"
          className="account-card-flip-trigger absolute inset-0 z-10 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-4"
          aria-label={onOpenDetails ? `View card details for ${account.name}` : expanded ? `Show front of ${account.name}` : `Show back of ${account.name}`}
          aria-haspopup={onOpenDetails ? 'dialog' : undefined}
          aria-expanded={onOpenDetails ? undefined : expanded}
          onClick={onOpenDetails ?? flip}
        />
        <motion.div
          className="account-card-drawer-3d"
          style={{ rotateX, rotateY, willChange: rasterHint }}
        >
          <motion.div
            className="account-card-drawer-3d"
            style={{ willChange: rasterHint }}
            initial={false}
            animate={{ rotateY: expanded ? 180 : 0 }}
            transition={reduced ? { duration: 0 } : expanded ? CARD_FLIP_OPEN : CARD_FLIP_CLOSE}
          >
            <div className="account-card-drawer-side" aria-hidden={expanded} inert>
              <AccountCardFace
                account={account}
                artId={artId}
                animateBalance={animateBalance}
                faceRef={faceRef}
                artworkOnly={artworkOnly}
                surface="vestry"
                frozen={frozen}
                className={`${faceClassName} h-full w-full`}
                overlay={
                  <motion.div
                    className="account-card-drawer-reflection"
                    style={{ background: frontLight, opacity: lightOpacity }}
                  />
                }
              />
            </div>
            <div
              className="account-card-drawer-side account-card-drawer-back"
              aria-hidden={!expanded}
              inert
            >
              <AccountCardFace
                account={account}
                artId={artId}
                surface="vestry"
                side="back"
                artworkOnly={artworkOnly}
                frozen={frozen}
                className={`${faceClassName} h-full w-full`}
                overlay={
                  <motion.div
                    className="account-card-drawer-reflection"
                    style={{ background: backLight, opacity: lightOpacity }}
                  />
                }
              />
            </div>
          </motion.div>
        </motion.div>
      </motion.div>
      {flight && <AccountCardFlight account={account} flight={flight} onComplete={finish} artworkOnly={artworkOnly} />}
    </div>
  )
}
