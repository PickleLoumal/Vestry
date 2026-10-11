import { toastIcons } from '@/components/ui/toast-icons'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const getMenuBarPreferences = vi.hoisted(() => vi.fn())
const setMenuBarPreferences = vi.hoisted(() => vi.fn())
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }))

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  // biome-ignore lint/style/useNamingConvention: mirrors the component export.
  AccountsWorkspaceHeader: () => null,
}))
vi.mock('sonner', () => ({ toast }))

import { MenuBarSetting } from '@/components/settings/MenuBarSetting'

describe('DesktopSettingsPage', () => {
  beforeEach(() => {
    getMenuBarPreferences.mockReset()
    setMenuBarPreferences.mockReset()
    toast.error.mockReset()
    toast.success.mockReset()
    window.vestryDesktop = {
      getMenuBarPreferences,
      setMenuBarPreferences,
    } as never
  })

  it('loads and updates the native menu bar preference through the desktop bridge', async () => {
    getMenuBarPreferences.mockResolvedValueOnce({ supported: true, enabled: true })
    setMenuBarPreferences.mockResolvedValueOnce({ supported: true, enabled: false })

    render(<MenuBarSetting />)

    const menuBarSwitch = await screen.findByRole('switch', { name: 'Show in menu bar' })
    expect(menuBarSwitch).toBeChecked()

    await userEvent.click(menuBarSwitch)

    await waitFor(() => {
      expect(setMenuBarPreferences).toHaveBeenCalledWith({ enabled: false })
    })
    expect(menuBarSwitch).not.toBeChecked()
    expect(toast.success).toHaveBeenCalledWith('Vestry removed from the menu bar', {
      icon: toastIcons.delete,
    })
  })

  it('keeps the current value when Electron cannot save the preference', async () => {
    getMenuBarPreferences.mockResolvedValueOnce({ supported: true, enabled: true })
    setMenuBarPreferences.mockRejectedValueOnce(new Error('IPC unavailable'))

    render(<MenuBarSetting />)

    const menuBarSwitch = await screen.findByRole('switch', { name: 'Show in menu bar' })
    await userEvent.click(menuBarSwitch)

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Could not update the menu bar', {
        description: 'IPC unavailable',
      })
    })
    expect(menuBarSwitch).toBeChecked()
  })
})
