export interface NotificationCountSpring {
  position: number
  velocity: number
}

/** Linear's normalized react-spring width/opacity contract, in milliseconds.
 * Use the same 1ms integration and rest thresholds, rather than applying
 * stiffness to a pixel width (which changes its settling time by digit count).
 */
export function advanceNotificationCountSpring(
  state: NotificationCountSpring,
  target: number,
  elapsed: number
): boolean {
  for (let step = 0; step < Math.ceil(Math.min(64, elapsed)); step++) {
    if (Math.abs(state.velocity) <= 0.001 && Math.abs(target - state.position) <= 0.01) {
      state.position = target
      state.velocity = 0
      return true
    }
    state.velocity += -2000 * 0.000001 * (state.position - target) - 100 * 0.001 * state.velocity
    state.position += state.velocity
  }
  return false
}
