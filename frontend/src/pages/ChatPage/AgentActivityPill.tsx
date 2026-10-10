import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { type OrbState, ThinkingOrb } from 'thinking-orbs'
import { useTheme } from 'next-themes'

export type AgentActivityState = 'searching' | 'thinking' | 'solving'

const AGENT_ACTIVITY_CONTENT: Record<AgentActivityState, { orbState: OrbState; label: string }> = {
  searching: { orbState: 'searching', label: 'Agent searching…' },
  thinking: { orbState: 'composing', label: 'Agent thinking…' },
  solving: { orbState: 'solving', label: 'Agent solving…' },
}

export function AgentActivityPill({ state }: { state: AgentActivityState | null }) {
  const prefersReducedMotion = useReducedMotion()
  const { resolvedTheme } = useTheme()
  const content = state ? AGENT_ACTIVITY_CONTENT[state] : null

  return (
    <AnimatePresence mode="wait">
      {content ? (
        <motion.output
          key={state}
          initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
          transition={{ duration: prefersReducedMotion ? 0.12 : 0.2, ease: 'easeInOut' }}
          aria-live="polite"
          className="thinking-orbs-light-pill inline-flex h-8 cursor-default items-center gap-1.5 rounded-full bg-(--pill-fill) pr-3 pl-1.5 font-inherit text-[11px] leading-[13px] text-(--pill-fg) shadow-(--pill-stroke)"
        >
          <ThinkingOrb state={content.orbState} size={20} theme={resolvedTheme === 'dark' ? 'dark' : 'light'} />
          <span className="t-shimmer" data-text={content.label}>
            {content.label}
          </span>
        </motion.output>
      ) : null}
    </AnimatePresence>
  )
}
