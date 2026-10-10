import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { InvitationMacDownload } from './InvitationMacDownload'

describe('invitation download opening time', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    cleanup()
    vi.useRealTimers()
  })

  it('has no download destination before 14:30 Hong Kong time and unlocks without reloading', () => {
    vi.setSystemTime(new Date('2026-10-08T14:29:59+08:00'))
    render(<InvitationMacDownload />)
    const unavailable = screen.getByText('00:00:01').closest('a')
    expect(unavailable).not.toHaveAttribute('href')
    expect(unavailable).toHaveAttribute('aria-disabled', 'true')
    act(() => vi.advanceTimersByTime(1000))
    expect(screen.getByRole('link', { name: /Download for macOS/ })).toHaveAttribute(
      'href',
      expect.stringContaining('-arm64.dmg')
    )
  })

  it('updates the countdown each second and opens exactly at a fractional final boundary', () => {
    vi.setSystemTime(new Date('2026-10-08T14:29:57.500+08:00'))
    render(<InvitationMacDownload />)
    expect(screen.getByText('00:00:03')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1000))
    expect(screen.getByText('00:00:02')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(1000))
    expect(screen.getByText('00:00:01')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(500))
    expect(screen.getByRole('link', { name: /Download for macOS/ })).toHaveAttribute(
      'href',
      expect.stringContaining('-arm64.dmg')
    )
  })

  it('allows download when the page is opened at the opening time', () => {
    vi.setSystemTime(new Date('2026-10-08T14:30:00+08:00'))
    render(<InvitationMacDownload />)
    const link = screen.getByRole('link', { name: /Download for macOS.*0\.2\.99/ })
    expect(link).not.toHaveAttribute('aria-disabled')
    expect(link).toHaveAttribute(
      'href',
      'https://github.com/PickleLoumal/Vestry-Releases/releases/download/v0.2.99/Vestry-0.2.99-arm64.dmg'
    )
  })

  it('rechecks availability when a suspended page regains focus', () => {
    vi.setSystemTime(new Date('2026-10-08T08:00:00+08:00'))
    render(<InvitationMacDownload />)
    vi.setSystemTime(new Date('2026-10-08T14:31:00+08:00'))
    act(() => window.dispatchEvent(new Event('focus')))
    expect(screen.getByRole('link', { name: /Download for macOS/ })).toHaveAttribute(
      'href',
      expect.stringContaining('-arm64.dmg')
    )
  })
})
