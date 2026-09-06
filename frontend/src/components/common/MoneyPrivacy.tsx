import { cn } from '@/lib/utils'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useId } from 'react'
import type { MoneyDisplayPartsValue } from './MoneyParts'

export type MoneyPrivacyMode = 'public' | 'private-wide' | 'private-compact'

// Recovered PrivacyModeContent motion constants; typography stays owned by MoneyParts.
export const PRIVACY_CHARACTER = { duration: 0.42, ease: [0.25, 0.1, 0.25, 1] as const }
export const PRIVACY_LAYOUT = { type: 'spring', stiffness: 500, damping: 33, mass: 0.5 } as const
const COMPACT = { ...PRIVACY_LAYOUT, damping: 20 }

function PrivacyDot() {
  const id = useId()
  return (
    <svg width={12} height={(12 * 16) / 15} viewBox="0 0 15 16" aria-hidden="true">
      <defs>
        <linearGradient id={`${id}-gradient`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity={0.13} />
          <stop offset="100%" stopColor="currentColor" stopOpacity={0.06} />
        </linearGradient>
        <mask id={`${id}-halo`}>
          <rect width="15" height="16" fill="white" />
          <circle cx="7.5" cy="7.5" r="7" fill="black" />
        </mask>
      </defs>
      <circle cx="7.5" cy="8" r="7.5" fill="white" fillOpacity={0.5} mask={`url(#${id}-halo)`} />
      <circle cx="7.5" cy="7.5" r="6" fill={`url(#${id}-gradient)`} />
      <circle cx="7.5" cy="7.5" r="6.5" fill="none" stroke="currentColor" strokeOpacity={0.15} />
    </svg>
  )
}

export function MoneyPrivacy({
  parts,
  mode,
  className,
  integerClassName,
  minorClassName,
  currencyClassName,
}: {
  parts: MoneyDisplayPartsValue
  mode: MoneyPrivacyMode
  className?: string
  integerClassName?: string
  minorClassName?: string
  currencyClassName?: string
}) {
  const reduced = useReducedMotion()
  const hidden = mode !== 'public'
  const layout = reduced ? { duration: 0 } : mode === 'private-compact' ? COMPACT : PRIVACY_LAYOUT
  let digitIndex = 0
  const characters = [
    { text: parts.sign + parts.integer, className: integerClassName },
    { text: parts.fraction ?? '', className: minorClassName },
    { text: parts.currency ? ` ${parts.currency}` : '', className: currencyClassName },
  ].flatMap((part, partIndex) =>
    [...part.text].map((char, index) => {
      // Source behavior: every digit morphs, including fractional digits.
      // Only punctuation and the currency fade without becoming dots.
      const digit = /[0-9]/.test(char)
      return {
        char,
        digit,
        digitIndex: digit ? digitIndex++ : -1,
        key: `${partIndex}-${index}`,
        className: part.className,
      }
    })
  )
  const visible =
    mode === 'private-compact' ? characters.filter((c) => c.digit && c.digitIndex < 6) : characters
  const label = `${parts.sign}${parts.integer}${parts.fraction ?? ''}${parts.currency ? ` ${parts.currency}` : ''}`
  return (
    <span
      className={className}
      aria-label={hidden ? 'Balance hidden' : label}
      data-money-privacy={mode}
    >
      <motion.span
        aria-hidden
        layout={!reduced}
        transition={layout}
        style={{ display: 'inline-flex', alignItems: 'baseline', position: 'relative' }}
      >
        <AnimatePresence initial={false} mode="popLayout">
          {visible.map((c, index) => {
            const delay = reduced ? 0 : (c.digit ? c.digitIndex : index) * 0.022
            const transition = reduced ? { duration: 0 } : { ...PRIVACY_CHARACTER, delay }
            // Source punctuation ink dims first, then fades after 400ms.
            const removal = reduced
              ? { duration: 0 }
              : {
                  ...PRIVACY_CHARACTER,
                  delay: hidden ? delay + 0.4 : delay,
                }
            return c.digit ? (
              <motion.span
                key={c.key}
                layout={!reduced}
                className={cn(
                  hidden ? integerClassName : c.className,
                  'relative inline-block text-center'
                )}
                data-privacy-digit
                style={{ width: '0.92ch', lineHeight: 1 }}
                initial={{ opacity: 0, scale: reduced ? 1 : 0.5 }}
                animate={{ opacity: 1, scale: 1, filter: 'blur(0px)' }}
                exit={{
                  opacity: 0,
                  scale: reduced ? 1 : 0.7,
                  filter: reduced ? 'none' : 'blur(3px)',
                  transition: reduced
                    ? { duration: 0 }
                    : {
                        duration: 0.16,
                        delay: (digitIndex - 1 - c.digitIndex) * 0.05,
                        ease: 'easeOut',
                      },
                }}
                transition={{ ...(reduced ? { duration: 0 } : PRIVACY_LAYOUT), layout }}
              >
                <motion.span
                  initial={false}
                  animate={{
                    opacity: hidden ? 0 : 1,
                    y: hidden && !reduced ? -8 : 0,
                    filter: hidden && !reduced ? 'blur(3px)' : 'blur(0px)',
                  }}
                  transition={transition}
                  className="inline-block"
                >
                  {c.char}
                </motion.span>
                <motion.span
                  initial={false}
                  animate={{
                    opacity: hidden ? 1 : 0,
                    y: hidden || reduced ? 0 : 8,
                    filter: hidden || reduced ? 'blur(0px)' : 'blur(3px)',
                  }}
                  transition={transition}
                  className="pointer-events-none absolute inset-0 flex items-center justify-center"
                >
                  <PrivacyDot />
                </motion.span>
              </motion.span>
            ) : (
              <motion.span
                key={c.key}
                layout={!reduced}
                className={c.className}
                style={{ display: 'inline-block', whiteSpace: 'pre' }}
                initial={{ opacity: 0 }}
                animate={{
                  opacity: hidden ? 0 : 1,
                  filter: hidden && !reduced ? 'blur(3px)' : 'blur(0px)',
                }}
                exit={{ opacity: 0, transition: { duration: reduced ? 0 : 0.14, ease: 'easeOut' } }}
                transition={{
                  ...(reduced ? { duration: 0 } : PRIVACY_LAYOUT),
                  layout,
                  opacity: removal,
                  filter: removal,
                }}
              >
                <motion.span
                  initial={false}
                  animate={{ opacity: hidden ? 0.28 : 1 }}
                  transition={transition}
                >
                  {c.char}
                </motion.span>
              </motion.span>
            )
          })}
        </AnimatePresence>
      </motion.span>
    </span>
  )
}
