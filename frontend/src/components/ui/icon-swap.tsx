import type { ReactNode } from 'react'

// Transitions.dev — Icon swap (React, self-contained)
// Idempotent (guarded by element id) and SSR-safe (no-ops without document).

const __TRANSITION_STYLES = `
:root {
  --icon-swap-dur: 200ms;
  --icon-swap-blur: 2px;
  --icon-swap-start-scale: 0.25;
  --icon-swap-ease: ease-in-out;
}

.t-icon-swap {
  position: relative;
  display: inline-grid;
}
.t-icon-swap .t-icon {
  grid-area: 1 / 1;
  transition:
    opacity   var(--icon-swap-dur) var(--icon-swap-ease),
    filter    var(--icon-swap-dur) var(--icon-swap-ease),
    transform var(--icon-swap-dur) var(--icon-swap-ease);
  will-change: opacity, filter, transform;
}
.t-icon-swap[data-state="a"] .t-icon[data-icon="a"],
.t-icon-swap[data-state="b"] .t-icon[data-icon="b"] {
  opacity: 1;
  filter: blur(0);
  transform: scale(1);
}
.t-icon-swap[data-state="a"] .t-icon[data-icon="b"],
.t-icon-swap[data-state="b"] .t-icon[data-icon="a"] {
  opacity: 0;
  filter: blur(var(--icon-swap-blur));
  transform: scale(var(--icon-swap-start-scale));
}

@media (prefers-reduced-motion: reduce) {
  .t-icon-swap .t-icon { transition: none !important; }
}
`

function ensureIconSwapStyles(): void {
  if (typeof document === 'undefined' || document.getElementById('transitions-p5')) {
    return
  }
  const el = document.createElement('style')
  el.id = 'transitions-p5'
  el.textContent = __TRANSITION_STYLES
  document.head.appendChild(el)
}

/** Pair with `.t-icon-swap` + `data-state` a/b (controlled). */
export function IconSwapPair({
  state,
  iconA,
  iconB,
}: {
  state: 'a' | 'b'
  iconA: ReactNode
  iconB: ReactNode
}): ReactNode {
  ensureIconSwapStyles()
  return (
    <span className="t-icon-swap" data-state={state}>
      <span className="t-icon" data-icon="a">
        {iconA}
      </span>
      <span className="t-icon" data-icon="b">
        {iconB}
      </span>
    </span>
  )
}
