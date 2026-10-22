import type {
  DesktopUpdateSettings,
  DesktopUpdateStatus,
  VestryDesktopApi,
} from '@/types/vestry-desktop'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { UpdateSettings } from './UpdateSettings'

let preferences: DesktopUpdateSettings
let listener: (status: DesktopUpdateStatus) => void
const unsubscribe = vi.fn()
const desktop = {
  getUpdatePreferences: vi.fn(),
  setUpdatePreferences: vi.fn(),
  getUpdateStatus: vi.fn(),
  onUpdateStatus: vi.fn(),
  checkForUpdates: vi.fn(),
  installUpdate: vi.fn(),
}

beforeEach(() => {
  vi.resetAllMocks()
  preferences = { supported: true, autoCheck: true, autoDownload: true, channel: 'stable' }
  desktop.getUpdatePreferences.mockImplementation(async () => preferences)
  desktop.setUpdatePreferences.mockImplementation(async (next) => {
    preferences = { ...next, supported: true }
    return preferences
  })
  desktop.getUpdateStatus.mockResolvedValue({ phase: 'idle', sequence: 0 })
  desktop.onUpdateStatus.mockImplementation((callback) => {
    listener = callback
    return unsubscribe
  })
  desktop.checkForUpdates.mockResolvedValue(undefined)
  desktop.installUpdate.mockResolvedValue(undefined)
  window.vestryDesktop = desktop as unknown as VestryDesktopApi
})

afterEach(() => {
  window.vestryDesktop = undefined
})

describe('UpdateSettings', () => {
  it('saves switches and channel and restores their committed values after remount', async () => {
    const user = userEvent.setup()
    const view = render(<UpdateSettings />)
    const autoCheck = await screen.findByRole('switch', { name: 'Automatically check for updates' })
    await waitFor(() => expect(autoCheck).toBeEnabled())
    expect(autoCheck).toBeChecked()
    await user.click(autoCheck)
    await user.click(screen.getByRole('switch', { name: 'Automatically download updates' }))
    await user.click(screen.getByRole('combobox', { name: 'Release channel' }))
    await user.click(screen.getByRole('button', { name: 'Beta', exact: true }))
    await waitFor(() =>
      expect(desktop.setUpdatePreferences).toHaveBeenLastCalledWith({
        autoCheck: false,
        autoDownload: false,
        channel: 'beta',
      })
    )
    view.unmount()
    expect(unsubscribe).toHaveBeenCalledOnce()
    render(<UpdateSettings />)
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'Release channel' })).toHaveTextContent('Beta')
    )
    expect(
      screen.getByRole('switch', { name: 'Automatically check for updates' })
    ).not.toBeChecked()
    expect(screen.getByRole('switch', { name: 'Automatically download updates' })).not.toBeChecked()
  })

  it('retains committed values and allows retry when saving fails', async () => {
    desktop.setUpdatePreferences.mockRejectedValueOnce(new Error('disk full'))
    render(<UpdateSettings />)
    const control = screen.getByRole('switch', { name: 'Automatically download updates' })
    await waitFor(() => expect(control).toBeEnabled())
    await userEvent.click(control)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save')
    expect(control).toBeChecked()
    expect(control).toBeEnabled()
    await userEvent.click(control)
    await waitFor(() => expect(control).not.toBeChecked())
  })

  it('checks manually, offers a download, then locks the channel through installation', async () => {
    render(<UpdateSettings />)
    const button = screen.getByRole('button', { name: 'Check for updates' })
    await waitFor(() => expect(button).toBeEnabled())
    await userEvent.click(button)
    expect(desktop.checkForUpdates).toHaveBeenCalledOnce()
    act(() => listener({ phase: 'available', version: '1.1.0', sequence: 1 }))
    await userEvent.click(screen.getByRole('button', { name: 'Download update' }))
    expect(desktop.checkForUpdates).toHaveBeenCalledTimes(2)
    act(() => listener({ phase: 'staging', version: '1.1.0', sequence: 2 }))
    expect(screen.getByRole('combobox', { name: 'Release channel' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Preparing update…' })).toBeDisabled()
    act(() => listener({ phase: 'ready', version: '1.1.0', sequence: 3 }))
    await userEvent.click(screen.getByRole('button', { name: 'Restart to Update' }))
    expect(desktop.installUpdate).toHaveBeenCalledOnce()
    expect(screen.getByRole('combobox', { name: 'Release channel' })).toBeDisabled()
  })

  it('keeps a newer event when the initial status request resolves late', async () => {
    let resolveStatus!: (status: DesktopUpdateStatus) => void
    desktop.getUpdateStatus.mockReturnValue(
      new Promise((resolve) => {
        resolveStatus = resolve
      })
    )
    render(<UpdateSettings />)
    act(() =>
      listener({
        phase: 'downloading',
        sequence: 5,
        version: '1.1.0',
        percent: 10,
        transferred: 1,
        total: 10,
        bytesPerSecond: 1,
      })
    )
    await act(async () => resolveStatus({ phase: 'idle', sequence: 0 }))
    expect(screen.getByRole('button', { name: 'Downloading…' })).toBeDisabled()
  })

  it('reports load failures and unavailable installations without enabled controls', async () => {
    desktop.getUpdatePreferences.mockRejectedValueOnce(new Error('offline'))
    const view = render(<UpdateSettings />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load')
    expect(screen.getByRole('button', { name: 'Check for updates' })).toBeDisabled()
    view.unmount()
    preferences.supported = false
    render(<UpdateSettings />)
    expect(
      await screen.findByText(
        'The update service could not start. Quit and reopen Vestry to try again.'
      )
    ).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Automatically check for updates' })).toBeDisabled()
  })

  it.each([
    ['development', 'Automatic updates are disabled in development builds.'],
    ['disabled', 'Automatic updates are disabled in this installation.'],
    [
      'initialization-failed',
      'The update service could not start. Quit and reopen Vestry to try again.',
    ],
  ] as const)('explains %s without misidentifying an installed app', async (reason, message) => {
    preferences = { ...preferences, supported: false, unavailableReason: reason }
    render(<UpdateSettings />)
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check for updates' })).toBeDisabled()
  })

  it('hides desktop updates on the web', () => {
    window.vestryDesktop = undefined
    render(<UpdateSettings />)
    expect(screen.queryByRole('heading', { name: 'Updates' })).not.toBeInTheDocument()
  })
})
