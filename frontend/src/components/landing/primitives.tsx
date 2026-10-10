/**
 * Shared landing-page layout primitives — Ramp-style: big centered section
 * headline, warm-gray containers, white app-window frames for vignettes.
 * Used by FeatureSections and the surface sections (Wallet, Foresight,
 * Subscriptions, Travel).
 */

import type { ReactNode } from 'react'
import { ScrollReveal } from './motion'

export function SectionHeader({
  eyebrow,
  title,
  sub,
}: {
  eyebrow: string
  title: string
  sub?: string
}) {
  return (
    <ScrollReveal className="text-center">
      <div className="text-[13px] tracking-tight text-muted-foreground mb-4">{eyebrow}</div>
      <h2 className="text-[34px] md:text-[46px] font-medium leading-[1.05] tracking-[-0.025em] text-foreground max-w-[22ch] mx-auto text-balance">
        {title}
      </h2>
      {sub ? (
        <p className="mt-5 text-[15px] md:text-[16px] text-secondary-text leading-[1.65] tracking-[-0.01em] max-w-[56ch] mx-auto">
          {sub}
        </p>
      ) : null}
    </ScrollReveal>
  )
}

/**
 * Ramp-style left-aligned section opener: big quiet headline, optional
 * one-or-two line sub. No centering — the grid below carries the weight.
 */
export function SectionTitle({
  title,
  sub,
  id,
}: {
  title: string
  sub?: string
  id?: string
}) {
  return (
    <ScrollReveal>
      <div id={id} className="scroll-mt-24">
        <h2 className="text-[36px] md:text-[48px] font-medium leading-[1.05] tracking-[-0.025em] text-foreground max-w-[24ch] text-balance whitespace-pre-line">
          {title}
        </h2>
        {sub ? (
          <p className="mt-4 text-[15px] md:text-[17px] text-secondary-text leading-[1.6] tracking-[-0.01em] max-w-[58ch]">
            {sub}
          </p>
        ) : null}
      </div>
    </ScrollReveal>
  )
}

/**
 * Ramp big tile: title + body inside the warm-gray container, visual below.
 * Used for the two-up rows where the product demo carries the card.
 */
export function BigTile({
  title,
  body,
  children,
  delay = 0,
  className = '',
}: {
  title: string
  body: string
  children?: ReactNode
  delay?: number
  className?: string
}) {
  return (
    <ScrollReveal delay={delay} className={className}>
      <div className="h-full bg-warm-panel rounded-[20px] px-6 md:px-9 pt-8 md:pt-10 pb-7 md:pb-9 flex flex-col">
        <h3 className="text-[22px] md:text-[26px] font-medium leading-[1.2] tracking-[-0.02em] text-foreground text-balance max-w-[24ch]">
          {title}
        </h3>
        <p className="mt-3 text-[14px] md:text-[15px] text-secondary-text leading-[1.65] tracking-[-0.005em] max-w-[52ch]">
          {body}
        </p>
        {children ? (
          <div className="mt-8 flex-1 flex flex-col justify-end min-w-0">{children}</div>
        ) : null}
      </div>
    </ScrollReveal>
  )
}

/**
 * Ramp small tile: the visual sits alone in the gray container; the caption
 * (bold one-liner + gray body) hangs below, outside the tile.
 */
export function SmallTile({
  title,
  body,
  children,
  delay = 0,
  className = '',
}: {
  title: string
  body: string
  children: ReactNode
  delay?: number
  className?: string
}) {
  return (
    <ScrollReveal
      delay={delay}
      className={`row-span-2 grid [grid-template-rows:subgrid] gap-5 ${className}`}
    >
      {/* Subgrid: every tile in the row shares row 1 (gray block) and row 2
          (caption), so gray blocks are exactly equal height regardless of
          caption length. The white window keeps its natural size, centered. */}
      <div className="bg-warm-panel rounded-[20px] p-5 md:p-6 flex flex-col justify-center min-w-0 [&>*]:w-full">
        {children}
      </div>
      <div className="px-0.5">
        <h3 className="text-[15px] md:text-[16px] font-medium tracking-tight text-foreground">
          {title}
        </h3>
        <p className="mt-1.5 text-[13px] md:text-[14px] text-secondary-text leading-[1.6] tracking-[-0.005em]">
          {body}
        </p>
      </div>
    </ScrollReveal>
  )
}

export function FeatureCard({
  title,
  body,
  children,
  span = 6,
  delay = 0,
}: {
  title: string
  body: string
  children?: ReactNode
  span?: 5 | 6 | 7 | 12
  delay?: number
}) {
  const spanClass = {
    5: 'lg:col-span-5',
    6: 'lg:col-span-6',
    7: 'lg:col-span-7',
    12: 'lg:col-span-12',
  }[span]

  return (
    <ScrollReveal delay={delay} className={spanClass}>
      <div className="h-full bg-warm-canvas rounded-[20px] p-6 md:p-8 flex flex-col">
        <h3 className="text-[19px] md:text-[21px] font-medium leading-[1.25] tracking-[-0.02em] text-foreground mb-3 text-balance">
          {title}
        </h3>
        <p className="text-[14px] text-secondary-text leading-[1.65] tracking-[-0.005em] max-w-[52ch]">
          {body}
        </p>
        {children ? <div className="mt-6 flex-1 flex flex-col justify-end">{children}</div> : null}
      </div>
    </ScrollReveal>
  )
}

/** White app-window frame for product vignettes inside gray cards. */
export function AppWindow({ children }: { children: ReactNode }) {
  return (
    <div className="bg-background rounded-2xl ring-1 ring-foreground/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] p-4 md:p-5">
      {children}
    </div>
  )
}

/** Chat bubble, mirroring the real chat surface. */
export function UserBubble({
  children,
  align = 'right',
  tone = 'paper',
}: {
  children: ReactNode
  align?: 'left' | 'right'
  tone?: 'soft' | 'paper'
}) {
  const alignment = align === 'left' ? 'justify-start' : 'justify-end'
  const radius = align === 'left' ? 'rounded-bl-md' : 'rounded-br-md'
  const surface =
    tone === 'paper'
      ? 'border border-transparent bg-card text-card-foreground shadow-[0_0_0_1px_rgba(0,0,0,0.02),0_6px_16px_rgba(0,0,0,0.025)]'
      : 'bg-muted text-strong'

  return (
    <div className={`flex ${alignment}`}>
      <div
        className={`max-w-[85%] rounded-2xl ${radius} ${surface} px-4 py-2.5 text-[14px] leading-[1.6] tracking-tight`}
      >
        {children}
      </div>
    </div>
  )
}

/** Assistant/system reply bubble for compact landing-page chat excerpts. */
export function AssistantBubble({ children }: { children: ReactNode }) {
  return (
    <div className="flex justify-start">
      <div className="max-w-[85%] rounded-2xl rounded-bl-md bg-zinc-700 px-4 py-2.5 text-[14px] leading-[1.6] tracking-tight text-white shadow-[0_6px_16px_rgba(0,0,0,0.055)]">
        {children}
      </div>
    </div>
  )
}

/**
 * One feature, one container — Ramp-style standalone block. Text column and
 * live demo column, alternating sides for rhythm.
 */
export function FeatureBlock({
  title,
  body,
  children,
  afterTitle,
  textFooter,
  bottomFooter,
  textFooterGap = 'normal',
  reverse = false,
  layout = 'split',
  delay = 0,
}: {
  title: string
  body: string
  children: ReactNode
  afterTitle?: ReactNode
  textFooter?: ReactNode
  bottomFooter?: ReactNode
  textFooterGap?: 'normal' | 'loose'
  reverse?: boolean
  layout?: 'split' | 'stack' | 'stack-visual-first'
  delay?: number
}) {
  const textFooterMargin = textFooterGap === 'loose' ? 'mt-10' : 'mt-6'
  const isStack = layout === 'stack' || layout === 'stack-visual-first'
  const visualFirst = isStack

  return (
    <ScrollReveal delay={delay} className="h-full">
      <div className="relative h-full bg-warm-canvas rounded-[24px] px-6 md:px-12 py-12 md:py-16">
        <div
          className={
            isStack
              ? 'flex h-full flex-col justify-center gap-10'
              : 'grid h-full grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-16 items-center'
          }
        >
          <div
            className={
              visualFirst
                ? 'order-2 mx-auto w-full max-w-[520px]'
                : isStack
                  ? 'max-w-[58ch]'
                  : `lg:col-span-5 ${reverse ? 'lg:order-2' : ''}`
            }
          >
            <h3 className="text-[24px] md:text-[30px] font-medium leading-[1.15] tracking-[-0.025em] text-foreground text-balance">
              {title}
            </h3>
            {afterTitle ? <div className="mt-4 max-w-[44ch]">{afterTitle}</div> : null}
            <p className="mt-4 text-[14px] md:text-[15px] text-secondary-text leading-[1.7] tracking-[-0.005em] max-w-[44ch]">
              {body}
            </p>
            {textFooter ? (
              <div className={`${textFooterMargin} max-w-[44ch]`}>{textFooter}</div>
            ) : null}
          </div>
          <div
            className={
              visualFirst
                ? 'order-1 mx-auto w-full max-w-[520px] min-w-0'
                : isStack
                  ? 'min-w-0'
                  : `lg:col-span-7 min-w-0 ${reverse ? 'lg:order-1' : ''}`
            }
          >
            {children}
          </div>
        </div>
        {bottomFooter ? (
          <div className="mt-8 max-w-[44ch] lg:absolute lg:bottom-20 lg:left-12 lg:mt-0">
            {bottomFooter}
          </div>
        ) : null}
      </div>
    </ScrollReveal>
  )
}
