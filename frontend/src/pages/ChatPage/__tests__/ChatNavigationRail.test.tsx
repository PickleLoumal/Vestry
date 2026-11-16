import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatNavigationRail, chatNavigationItems } from '../ChatNavigationRail'
import type { ChatMessage } from '../types'

const previewRender = vi.hoisted(() => vi.fn())
vi.mock('react-markdown', () => ({
  default: ({ children }: { children: string }) => {
    previewRender(children)
    return children
  },
}))

const motion = vi.hoisted(() => ({ reduced: false }))
vi.mock('framer-motion', () => ({ useReducedMotion: () => motion.reduced }))

const message = (
  id: number,
  role: ChatMessage['role'],
  content = `Message ${id}`
): ChatMessage => ({
  id,
  role,
  content,
  timestamp: '2026-10-10T12:00:00Z',
})
const history = Array.from({ length: 4 }, (_, index) => [
  message(index * 2 + 1, 'user'),
  message(index * 2 + 2, 'strategist'),
]).flat()
const rect = (left = 0, top = 0, width = 800, height = 600) => ({
  left,
  top,
  right: left + width,
  bottom: top + height,
  x: left,
  y: top,
  width,
  height,
  toJSON: () => ({}),
})
let inset = 64
let resize: () => void
let intersect: IntersectionObserverCallback
let observed: Element[]
let disconnect: ReturnType<typeof vi.fn>

function mount(messages = history) {
  const scroll = document.createElement('div')
  const content = document.createElement('div')
  content.dataset.chatNavigationContent = ''
  scroll.append(content)
  for (let index = 0; index < messages.length; index++) {
    const row = document.createElement('div')
    row.dataset.chatMessageId = String(messages[index].id)
    row.dataset.chatTurnId = String(messages[index - (index % 2)].id)
    content.append(row)
    row.getBoundingClientRect = () => rect(64, index * 400 - scroll.scrollTop)
    const bubble = document.createElement('div')
    bubble.dataset.userMessageBubble = ''
    row.append(bubble)
  }
  scroll.getBoundingClientRect = () => rect()
  content.getBoundingClientRect = () => rect(inset)
  Object.defineProperty(scroll, 'offsetWidth', { value: 800 })
  const scrollTo = vi.fn()
  scroll.scrollTo = scrollTo
  document.body.append(scroll)
  const onNavigate = vi.fn()
  const props = { messages, scrollContainerRef: { current: scroll }, onNavigate }
  const result = render(<ChatNavigationRail {...props} />)
  return { ...result, scroll, content, scrollTo, onNavigate, props }
}

beforeEach(() => {
  inset = 64
  motion.reduced = false
  observed = []
  disconnect = vi.fn()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resize = callback
      }
      observe() {}
      disconnect() {
        disconnect()
      }
      unobserve() {}
    }
  )
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      constructor(callback: IntersectionObserverCallback) {
        intersect = callback
      }
      observe(node: Element) {
        observed.push(node)
      }
      unobserve() {}
      disconnect() {
        disconnect()
      }
    }
  )
})
afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('Codex conversation navigation', () => {
  it('labels attachment-only turns with the canonical attachment name', () => {
    const uploaded = {
      ...message(1, 'user', ''),
      files: [{ id: 'file-1', name: 'statement.pdf', mediaType: 'application/pdf',
        sourceId: 'source-1', relativePath: 'statement.pdf', sha256: 'a'.repeat(64),
        byteLength: 100, contentHref: '/files/file-1' }],
    }
    expect(chatNavigationItems([uploaded])).toEqual([
      { id: 1, label: 'statement.pdf', response: '' },
    ])
  })

  it('indexes user turns and uses canonical answers, excluding reasoning and tools', () => {
    const answer = {
      ...message(2, 'strategist', 'stale preview'),
      // biome-ignore lint/style/useNamingConvention: Canonical runtime field.
      document: { plain_text: 'Verified answer' },
      reasoningText: 'private reasoning',
    } as ChatMessage
    expect(
      chatNavigationItems([message(0, 'system'), message(1, 'user'), answer, message(3, 'user')])
    ).toEqual([
      { id: 1, label: 'Message 1', response: 'Verified answer' },
      { id: 3, label: 'Message 3', response: '' },
    ])
  })
  it('matches the four-message threshold and measured 48px gutter', () => {
    vi.useFakeTimers()
    const short = mount(history.slice(0, 6))
    expect(screen.queryByRole('navigation')).toBeNull()
    short.unmount()
    inset = 47
    mount()
    expect(screen.queryByRole('navigation')).toBeNull()
    inset = 48
    act(() => {
      resize()
      vi.advanceTimersByTime(20)
    })
    expect(screen.getAllByRole('button')).toHaveLength(4)
    inset = 32
    act(() => {
      resize()
      vi.advanceTimersByTime(20)
    })
    expect(screen.queryByRole('navigation')).toBeNull()
  })
  it('releases streaming follow before jumping and respects reduced motion', () => {
    const { scrollTo, onNavigate, rerender, props } = mount()
    fireEvent.click(screen.getByRole('button', { name: 'Jump to user message 2' }))
    expect(onNavigate).toHaveBeenCalledOnce()
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 800, behavior: 'smooth' })
    expect(onNavigate.mock.invocationCallOrder[0]).toBeLessThan(
      scrollTo.mock.invocationCallOrder[0]
    )
    motion.reduced = true
    // The mock has no matchMedia subscription; invalidate the memoized props.
    rerender(<ChatNavigationRail {...props} messages={[...props.messages]} />)
    fireEvent.click(screen.getByRole('button', { name: 'Jump to user message 3' }))
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 1600, behavior: 'instant' })
  })
  it('tracks visible answer rows as their user turn and observes appended answers', async () => {
    const { content } = mount()
    const row = content.querySelector('[data-chat-message-id="4"]')
    if (!row) throw new Error('Missing transcript fixture')
    act(() =>
      intersect(
        [{ target: row, isIntersecting: true }] as IntersectionObserverEntry[],
        {} as IntersectionObserver
      )
    )
    expect(screen.getByRole('button', { name: 'Jump to user message 2' })).toHaveAttribute(
      'aria-current',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Jump to user message 4' })).not.toHaveAttribute(
      'aria-current'
    )
    const appended = document.createElement('div')
    appended.dataset.chatTurnId = '7'
    await act(async () => {
      content.append(appended)
    })
    expect(observed).toContain(appended)
  })
  it('shows preview on keyboard focus and dismisses on Escape', async () => {
    mount()
    const button = screen.getByRole('button', { name: 'Jump to user message 2' })
    fireEvent.focus(button)
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Message 3Message 4')
    fireEvent.keyDown(button, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
  it('drags through turns instantly and suppresses the synthetic release click', () => {
    let frame: FrameRequestCallback = () => {}
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
      frame = callback
      return 1
    })
    const { scrollTo } = mount()
    const first = screen.getByRole('button', { name: 'Jump to user message 1' })
    const third = screen.getByRole('button', { name: 'Jump to user message 3' })
    first.setPointerCapture = vi.fn()
    Object.defineProperty(first, 'hasPointerCapture', { value: () => true, configurable: true })
    first.releasePointerCapture = vi.fn()
    document.elementFromPoint = vi.fn(() => third)
    fireEvent.pointerDown(first, { pointerId: 7, button: 0, buttons: 1 })
    fireEvent.pointerMove(first, { pointerId: 7, buttons: 1, clientY: 25 })
    expect(third).toHaveAttribute('data-scrub-target', 'true')
    expect(scrollTo).not.toHaveBeenCalled()
    act(() => frame(16))
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 1600, behavior: 'instant' })
    fireEvent.pointerUp(first, { pointerId: 7, button: 0 })
    fireEvent.click(first)
    expect(scrollTo).toHaveBeenCalledOnce()
    expect(first.releasePointerCapture).toHaveBeenCalledWith(7)
  })
  it('keeps one preview surface while hovering between markers', () => {
    mount()
    fireEvent.focus(screen.getByRole('button', { name: 'Jump to user message 2' }))
    const preview = screen.getByRole('tooltip')
    previewRender.mockClear()
    fireEvent.pointerEnter(screen.getByRole('button', { name: 'Jump to user message 3' }))
    expect(screen.getByRole('tooltip')).toBe(preview)
    expect(previewRender).toHaveBeenCalledExactlyOnceWith('Message 6')
    fireEvent.pointerEnter(screen.getByRole('button', { name: 'Jump to user message 3' }))
    expect(previewRender).toHaveBeenCalledTimes(1)
  })
  it('coalesces drag navigation and flushes the final target on release', () => {
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation(() => 1)
    const { scrollTo } = mount()
    const buttons = screen.getAllByRole('button')
    document.elementFromPoint = vi.fn(() => buttons[1])
    fireEvent.pointerDown(buttons[0], { pointerId: 7, button: 0, buttons: 1 })
    fireEvent.pointerMove(buttons[0], { pointerId: 7, buttons: 1, clientY: 15 })
    document.elementFromPoint = vi.fn(() => buttons[2])
    fireEvent.pointerMove(buttons[0], { pointerId: 7, buttons: 1, clientY: 25 })
    expect(scrollTo).not.toHaveBeenCalled()
    fireEvent.pointerUp(buttons[0], { pointerId: 7, button: 0 })
    expect(scrollTo).toHaveBeenCalledExactlyOnceWith({ top: 1600, behavior: 'instant' })
  })
  it('cleans up observers when switching sessions or unmounting', () => {
    const { unmount } = mount()
    unmount()
    expect(disconnect).toHaveBeenCalledTimes(2)
  })
})
