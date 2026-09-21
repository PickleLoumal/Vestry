import { readFileSync } from 'node:fs'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useRef, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type WorkspaceFileTab, WorkspaceFileTabs } from './WorkspaceFileTabs'

const css = readFileSync('src/components/chat-workspace/workspaceChrome.css', 'utf8')
const initial: WorkspaceFileTab[] = ['Alpha', 'Beta', 'Gamma'].map((title) => ({
  id: title,
  title,
  icon: 'document',
}))
let intersections: {
  callback: IntersectionObserverCallback
  options: IntersectionObserverInit
  node?: Element
}[]
let resizeCallbacks: Map<Element, Set<ResizeObserverCallback>>
function Harness() {
  const [tabs, setTabs] = useState(initial)
  const scrollPosition = useRef(0)
  const [active, setActive] = useState('Alpha')
  return (
    <>
      <style>{css}</style>
      <WorkspaceFileTabs
        tabs={tabs}
        activeId={active}
        scrollPosition={scrollPosition}
        onActivate={setActive}
        onClose={(id) => {
          setTabs((current) => current.filter((tab) => tab.id !== id))
          if (active === id) setActive(tabs.find((tab) => tab.id !== id)?.id ?? '')
        }}
        onReorder={(ids) =>
          setTabs((current) => ids.flatMap((id) => current.filter((tab) => tab.id === id)))
        }
        onDoubleClick={() => {}}
        afterSticky={<button type="button">Add</button>}
        after={<button type="button">Panel</button>}
      />
      <button
        type="button"
        onClick={() =>
          setTabs((tabs) => [...tabs, { id: 'Delta', title: 'Delta', icon: 'document' }])
        }
      >
        Open Delta
      </button>
      <output data-testid="order">{tabs.map((tab) => tab.id).join(',')}</output>
    </>
  )
}
const resize = (node: Element) =>
  act(() => {
    for (const callback of resizeCallbacks.get(node) ?? [])
      callback([{ target: node } as ResizeObserverEntry], {} as ResizeObserver)
  })
function closeGeometry(container: HTMLElement, overflowing = false) {
  const row = container.querySelector<HTMLElement>('.cw-tab-strip')!
  Object.defineProperty(row, 'offsetWidth', { configurable: true, value: 640 })
  container.querySelector<HTMLElement>('.cw-tab-content')!.style.width = '480px'
  const scroller = container.querySelector<HTMLElement>('.cw-tabs')!
  scroller.style.width = '420px'
  Object.defineProperty(scroller, 'clientWidth', { configurable: true, value: 420 })
  Object.defineProperty(scroller, 'scrollWidth', {
    configurable: true,
    value: overflowing ? 600 : 420,
  })
  container.querySelectorAll<HTMLElement>('.cw-tab').forEach((tab) => {
    tab.style.width = '140px'
    Object.defineProperty(tab, 'offsetWidth', { configurable: true, value: 140 })
  })
  return { row, scroller }
}
function pointerClose(name: string) {
  const button = screen.getByRole('button', { name: `Close ${name} tab` })
  fireEvent.pointerDown(button, { button: 0, isPrimary: true })
  fireEvent.mouseDown(button, { button: 0 })
  fireEvent.click(button)
}
beforeEach(() => {
  resizeCallbacks = new Map()
  intersections = []
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      entry: (typeof intersections)[number]
      constructor(callback: IntersectionObserverCallback, options: IntersectionObserverInit) {
        this.entry = { callback, options }
        intersections.push(this.entry)
      }
      observe(node: Element) {
        this.entry.node = node
      }
      unobserve() {}
      disconnect() {
        intersections = intersections.filter((entry) => entry !== this.entry)
      }
    }
  )
  vi.stubGlobal(
    'ResizeObserver',
    class {
      callback: ResizeObserverCallback
      constructor(callback: ResizeObserverCallback) {
        this.callback = callback
      }
      observe(node: Element) {
        const callbacks = resizeCallbacks.get(node) ?? new Set()
        callbacks.add(this.callback)
        resizeCallbacks.set(node, callbacks)
      }
      unobserve(node: Element) {
        resizeCallbacks.get(node)?.delete(this.callback)
      }
      disconnect() {
        for (const callbacks of resizeCallbacks.values()) callbacks.delete(this.callback)
      }
    }
  )
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('default workspace file tabs', () => {
  it('locks widths for repeated pointer closes, releases on leave, and clears when adding', async () => {
    const { container } = render(<Harness />)
    const { row } = closeGeometry(container)
    pointerClose('Beta')
    await waitFor(() => expect(container.querySelectorAll('.cw-tab')).toHaveLength(2))
    expect(container.querySelector<HTMLElement>('.cw-tab-items')?.style.width).toBe('283px')
    pointerClose('Gamma')
    await waitFor(() => expect(container.querySelectorAll('.cw-tab')).toHaveLength(1))
    expect(container.querySelector<HTMLElement>('.cw-tab-items')?.style.width).toBe('140px')
    fireEvent.pointerLeave(row.querySelector('.cw-tab-content')!)
    expect(container.querySelector<HTMLElement>('.cw-tab')?.style.flexGrow).toBe('1')
    fireEvent.click(screen.getByRole('button', { name: 'Open Delta' }))
    expect(screen.getByTestId('order')).toHaveTextContent('Alpha,Delta')
    expect(container.querySelector<HTMLElement>('.cw-tab')?.style.flexBasis).toBe('0px')
  })
  it('uses the default flat primitive without Aura border or shadow', () => {
    const { container } = render(<Harness />)
    const face = container.querySelector<HTMLElement>('.cw-tab-face')!
    const chrome = container.querySelector<HTMLElement>('.cw-tab-chrome')!
    expect(getComputedStyle(face).height).toBe('28px')
    expect(getComputedStyle(face).maxWidth).toBe('156px')
    expect(getComputedStyle(chrome).boxShadow).toMatch(/^(none)?$/)
    expect(getComputedStyle(chrome).borderTopWidth).toMatch(/^(0px)?$/)
    expect(container.querySelector('.cw-tab-label-content')).toBeNull()
  })
  it('measures title overflow and preserves keyboard activation and close focus', async () => {
    const { container } = render(<Harness />)
    const label = container.querySelector<HTMLElement>('.cw-tab-label')!
    Object.defineProperty(label, 'scrollWidth', { configurable: true, value: 300 })
    Object.defineProperty(label, 'clientWidth', { configurable: true, value: 100 })
    resize(label)
    expect(label).toHaveAttribute('data-overflow', 'true')
    Object.defineProperty(label, 'clientWidth', { configurable: true, value: 400 })
    resize(label)
    expect(label).not.toHaveAttribute('data-overflow')
    const alpha = screen.getByRole('tab', { name: 'Alpha' })
    alpha.focus()
    fireEvent.keyDown(alpha, { key: 'End' })
    const gamma = screen.getByRole('tab', { name: 'Gamma' })
    expect(gamma).toHaveFocus()
    expect(gamma).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(gamma, { key: 'Delete' })
    await waitFor(() => expect(alpha).toHaveFocus())
    expect(screen.getByTestId('order')).toHaveTextContent('Alpha,Beta')
  })
  it('fades only the overflowing strip edges and excludes the sticky action width', () => {
    const { container } = render(<Harness />)
    const sticky = container.querySelector<HTMLElement>('.cw-tab-sticky-content')!
    vi.spyOn(sticky, 'getBoundingClientRect').mockReturnValue({ width: 28 } as DOMRect)
    resize(sticky)
    const scroller = container.querySelector('.cw-tabs')!
    const start = intersections.find(
      (entry) => entry.options.root === scroller && entry.options.rootMargin == null
    )!
    const end = intersections.find(
      (entry) => entry.options.root === scroller && entry.options.rootMargin === '0px -28px 0px 0px'
    )!
    act(() => {
      start.callback(
        [{ isIntersecting: true } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
      end.callback(
        [{ isIntersecting: false } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })
    expect(container.querySelector('.cw-tab-edge-start')).toHaveStyle({ opacity: '0' })
    expect(container.querySelector('.cw-tab-edge-end')).toHaveStyle({
      opacity: '1',
      insetInlineEnd: '28px',
    })
    act(() => {
      start.callback(
        [{ isIntersecting: false } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
      end.callback(
        [{ isIntersecting: true } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    })
    expect(container.querySelector('.cw-tab-edge-start')).toHaveStyle({ opacity: '1' })
    expect(container.querySelector('.cw-tab-edge-end')).toHaveStyle({ opacity: '0' })
  })
  it('middle-click closes a tab without activating it or starting a drag', () => {
    render(<Harness />)
    const beta = screen.getByRole('tab', { name: 'Beta' })
    fireEvent.pointerDown(beta, { button: 1, isPrimary: true, clientX: 200, clientY: 16 })
    fireEvent.mouseDown(beta, { button: 1 })
    fireEvent(beta, new MouseEvent('auxclick', { button: 1, bubbles: true, cancelable: true }))
    expect(screen.getByTestId('order')).toHaveTextContent('Alpha,Gamma')
    expect(screen.getByRole('tab', { name: 'Alpha' })).toHaveAttribute('aria-selected', 'true')
    expect(document.querySelector('[data-app-shell-tab-drag-preview]')).toBeNull()
  })
  it('uses real DnD sensors: threshold, live reorder, Escape rollback, and completed drop', async () => {
    const { container } = render(<Harness />)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement
    ) {
      const tab = this.closest('.cw-tab')
      const index = tab ? Array.from(container.querySelectorAll('.cw-tab')).indexOf(tab) : 0
      const width = tab ? 140 : 600
      const left = tab ? Math.max(0, index) * 141 : 0
      return {
        x: left,
        y: 0,
        left,
        right: left + width,
        top: 0,
        bottom: 32,
        width,
        height: 32,
        toJSON() {},
      }
    })
    const alpha = screen.getByRole('tab', { name: 'Alpha' })
    fireEvent.pointerDown(alpha, {
      button: 0,
      isPrimary: true,
      pointerId: 1,
      clientX: 30,
      clientY: 16,
    })
    fireEvent.pointerMove(document, { pointerId: 1, clientX: 34, clientY: 16 })
    expect(document.querySelector('[data-app-shell-tab-drag-preview]')).toBeNull()
    fireEvent.pointerMove(document, { pointerId: 1, clientX: 40, clientY: 16 })
    await waitFor(() =>
      expect(document.querySelector('[data-app-shell-tab-drag-preview]')).not.toBeNull()
    )
    fireEvent.pointerMove(document, { pointerId: 1, clientX: 230, clientY: 16 })
    await waitFor(() => expect(screen.getByTestId('order')).toHaveTextContent('Beta,Alpha,Gamma'))
    fireEvent.keyDown(document, { key: 'Escape', code: 'Escape' })
    await waitFor(() => expect(screen.getByTestId('order')).toHaveTextContent('Alpha,Beta,Gamma'))
    fireEvent.pointerDown(alpha, {
      button: 0,
      isPrimary: true,
      pointerId: 2,
      clientX: 30,
      clientY: 16,
    })
    fireEvent.pointerMove(document, { pointerId: 2, clientX: 40, clientY: 16 })
    fireEvent.pointerMove(document, { pointerId: 2, clientX: 230, clientY: 16 })
    await waitFor(() => expect(screen.getByTestId('order')).toHaveTextContent('Beta,Alpha,Gamma'))
    fireEvent.pointerUp(document, { pointerId: 2, clientX: 230, clientY: 16 })
    expect(screen.getByTestId('order')).toHaveTextContent('Beta,Alpha,Gamma')
    expect(alpha).toHaveAttribute('aria-selected', 'true')
  })
})
