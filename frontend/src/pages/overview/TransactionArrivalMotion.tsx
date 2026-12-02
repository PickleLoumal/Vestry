import { Component, type RefObject } from 'react'

interface Props {
  rows: readonly { id: string }[]
  listRef: RefObject<HTMLUListElement | null>
}
interface Snapshot {
  arrivals: Set<string>
  rects: Map<string, DOMRect>
}
const SHIFT = { duration: 300, easing: 'cubic-bezier(0.28, 0.48, 0.04, 1)' }
const REVEAL: KeyframeAnimationOptions = {
  duration: 250,
  delay: 75,
  easing: 'ease-out',
  fill: 'backwards',
}
const INPUT_EVENTS = ['pointerdown', 'pointerup', 'keydown'] as const

function arrivedIds(previous: Props['rows'], next: Props['rows']) {
  const positions = new Map(previous.map((row, index) => [row.id, index]))
  const arrivals = new Set<string>()
  let lowest = Number.POSITIVE_INFINITY
  let moves = 0
  for (let index = next.length - 1; index >= 0; index--) {
    const id = next[index].id
    const position = positions.get(id)
    if (position === undefined) arrivals.add(id)
    else {
      if (position > lowest) {
        arrivals.add(id)
        moves++
      }
      lowest = Math.min(lowest, position)
    }
  }
  return moves > 1 ? new Set<string>() : arrivals
}

/** Snapshot before React changes the DOM, as Linear's list-arrival boundary does. */
export class TransactionArrivalMotion extends Component<
  Props,
  Record<string, never>,
  Snapshot | null
> {
  private lastInputAt = Number.NEGATIVE_INFINITY
  private shifts = new Set<Animation>()
  private arrivals = new Set<Animation>()
  private recordInput = () => {
    this.lastInputAt = performance.now()
  }

  componentDidMount() {
    for (const event of INPUT_EVENTS)
      window.addEventListener(event, this.recordInput, { capture: true, passive: true })
  }

  componentWillUnmount() {
    for (const event of INPUT_EVENTS)
      window.removeEventListener(event, this.recordInput, { capture: true })
    this.cancelShifts()
    for (const animation of this.arrivals) animation.cancel()
    this.arrivals.clear()
  }

  shouldComponentUpdate(next: Props) {
    return next.rows !== this.props.rows
  }

  getSnapshotBeforeUpdate(previous: Props): Snapshot | null {
    if (performance.now() - this.lastInputAt < 300) {
      this.cancelShifts()
      return null
    }
    const list = this.props.listRef.current
    if (
      !list ||
      list.closest('[inert]') ||
      document.visibilityState !== 'visible' ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    )
      return null
    const arrivals = arrivedIds(previous.rows, this.props.rows)
    if (!arrivals.size || arrivals.size > 10) return null
    return {
      arrivals,
      rects: new Map(
        this.rowElements(list).map((row) => [
          row.dataset.transactionId!,
          row.getBoundingClientRect(),
        ])
      ),
    }
  }

  componentDidUpdate(_previous: Props, _state: Record<string, never>, snapshot: Snapshot | null) {
    const list = this.props.listRef.current
    if (!snapshot || !list) return
    this.cancelShifts()
    const viewport = list.closest<HTMLElement>('[data-overview-scroll]')?.getBoundingClientRect()
    const top = viewport?.top ?? 0
    const bottom = viewport?.bottom ?? window.innerHeight
    const visible = (rect: DOMRect) => rect.top < bottom && rect.bottom > top
    const nodes = this.rowElements(list)
    const ids = new Set(nodes.map((row) => row.dataset.transactionId))
    for (const [id, rect] of snapshot.rects) if (visible(rect) && !ids.has(id)) return
    for (const row of nodes) {
      if (!row.animate || row.closest('[inert]')) continue
      const id = row.dataset.transactionId!
      const rect = row.getBoundingClientRect()
      const previous = snapshot.rects.get(id)
      if (snapshot.arrivals.has(id)) {
        if (!visible(rect)) continue
        this.track(
          row.animate([{ clipPath: 'inset(0 0 100% 0)' }, { clipPath: 'inset(0)' }], SHIFT),
          this.arrivals
        )
        this.track(row.animate([{ opacity: 0 }, { opacity: 1 }], REVEAL), this.arrivals)
      } else if (
        previous &&
        Math.abs(previous.top - rect.top) >= 1 &&
        (visible(rect) || visible(previous))
      ) {
        this.track(
          row.animate(
            [
              { transform: `translateY(${previous.top - rect.top}px)` },
              { transform: 'translateY(0)' },
            ],
            SHIFT
          ),
          this.shifts
        )
      }
    }
  }

  private rowElements(list: HTMLUListElement) {
    return Array.from(list.querySelectorAll<HTMLLIElement>('[data-transaction-id]'))
  }
  private track(animation: Animation, set: Set<Animation>) {
    set.add(animation)
    animation.addEventListener('finish', () => set.delete(animation), { once: true })
  }
  private cancelShifts() {
    for (const animation of this.shifts) animation.cancel()
    this.shifts.clear()
  }
  render() {
    return null
  }
}
