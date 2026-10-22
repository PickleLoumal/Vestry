import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { flushSync } from 'react-dom'
import type { TransactionMetaField } from './TransactionCard'

export interface TransactionPillTarget {
  date: string
  id: string
  field: TransactionMetaField
  key: string
  generation: number
}
export interface TransactionPillState {
  current: TransactionPillTarget | null
  pending: TransactionPillTarget | null
  closing: boolean
}
const EMPTY: TransactionPillState = { current: null, pending: null, closing: false }
export function transactionPillKey(date: string, id: string, field: TransactionMetaField) {
  return JSON.stringify([date, id, field])
}
function findTrigger(key: string, availableOnly = true) {
  return Array.from(document.querySelectorAll<HTMLButtonElement>('[data-transaction-pill]')).find(
    (node) =>
      node.dataset.transactionPill === key &&
      (!availableOnly || (!node.disabled && !node.closest('[inert]')))
  )
}

export function requestTransactionPill(
  state: TransactionPillState,
  target: TransactionPillTarget
): TransactionPillState {
  if (!state.current) return { current: target, pending: null, closing: false }
  if (state.current.key === target.key) {
    return state.closing ? state : { ...state, closing: true, pending: null }
  }
  return { ...state, closing: true, pending: target }
}

interface TransactionPillMenu extends TransactionPillState {
  request: (date: string, id: string, field: TransactionMetaField) => void
  close: (generation: number) => void
  exited: (generation: number) => void
  dismissDate: (date: string) => void
}
const Context = createContext<TransactionPillMenu | null>(null)

/** One owner across all days: a closing editor stays mounted, with at most one pending target. */
export function TransactionPillMenuProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(EMPTY)
  const latest = useRef(state)
  latest.current = state
  const generation = useRef(0)
  const restoreFocus = useRef<string | null>(null)
  useLayoutEffect(() => {
    if (!state.current && restoreFocus.current)
      findTrigger(restoreFocus.current)?.focus({ preventScroll: true })
    restoreFocus.current = null
  }, [state.current])
  useEffect(() => {
    if (!state.closing || !state.current) return
    const target = state.current
    const frame = requestAnimationFrame(() => {
      if (latest.current.current?.generation === target.generation && latest.current.closing)
        findTrigger(target.key)?.focus({ preventScroll: true })
    })
    return () => cancelAnimationFrame(frame)
  }, [state.current, state.closing])
  const request = useCallback((date: string, id: string, field: TransactionMetaField) => {
    const target = {
      date,
      id,
      field,
      key: transactionPillKey(date, id, field),
      generation: ++generation.current,
    }
    setState((state) => requestTransactionPill(state, target))
  }, [])
  const close = useCallback((generation: number) => {
    setState((state) =>
      state.current?.generation === generation ? { ...state, closing: true } : state
    )
  }, [])
  const finish = useCallback((generation: number, detached = false) => {
    const previous = latest.current
    if (previous.current?.generation !== generation || (!previous.closing && !detached)) return
    const next = previous.pending && findTrigger(previous.pending.key) ? previous.pending : null
    // Prevent a duplicate completion, and never let an old save/animation close a newer editor.
    latest.current = next ? { current: next, pending: null, closing: false } : EMPTY
    restoreFocus.current = next ? null : previous.current.key
    setState(latest.current)
  }, [])
  const exited = useCallback(
    (generation: number) => {
      // Match the menu manager's exit → microtask → synchronous next-menu mount.
      queueMicrotask(() => flushSync(() => finish(generation)))
    },
    [finish]
  )
  useEffect(() => {
    if (!state.current) return
    const target = state.current
    let anchor = findTrigger(target.key, false)
    const checkAnchor = () => {
      if (anchor?.isConnected) return
      anchor = findTrigger(target.key, false)
      // A saved tag or deleted/refetched row can remove the editor before its exit runs.
      if (!anchor) finish(target.generation, true)
    }
    checkAnchor()
    const observer = new MutationObserver(checkAnchor)
    observer.observe(document.body, { childList: true, subtree: true })
    return () => observer.disconnect()
  }, [state.current, finish])
  const dismissDate = useCallback((date: string) => {
    setState((state) =>
      state.current?.date !== date && state.pending?.date !== date
        ? state
        : {
            ...state,
            closing: state.closing || state.current?.date === date,
            pending: state.pending?.date === date ? null : state.pending,
          }
    )
  }, [])
  return (
    <Context.Provider value={{ ...state, request, close, exited, dismissDate }}>
      {children}
    </Context.Provider>
  )
}

export function useTransactionPillMenu() {
  const value = useContext(Context)
  if (!value) throw new Error('Transaction pills require TransactionPillMenuProvider')
  return value
}

/** Only another transaction pill receives a backdrop click; never replay arbitrary page actions. */
export function forwardTransactionPillClick(element: HTMLElement) {
  const trigger = element.closest<HTMLButtonElement>('[data-transaction-pill]')
  if (trigger && !trigger.disabled && !trigger.closest('[inert]')) trigger.click()
}
