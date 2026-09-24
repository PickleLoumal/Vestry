import { Toaster } from '@/components/ui/sonner'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { Toaster as UniverToaster } from '@univerjs/design'
import coreEnUS from '@univerjs/preset-sheets-core/locales/en-US'
import { LocaleType, createUniver } from '@univerjs/presets'
import { BuiltInUIPart, INotificationService, IUIPartsService } from '@univerjs/ui'
import { toast } from 'sonner'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { workbookCorePreset } from './workbookCorePreset'

beforeEach(() => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockImplementation((media: string) => ({
      media,
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
})
afterEach(() => {
  toast.dismiss()
  cleanup()
  vi.unstubAllGlobals()
})

it('reproduces the upstream workbook host rendering the same app notification twice', async () => {
  render(
    <>
      <Toaster />
      <UniverToaster />
    </>
  )
  toast.error('Only pending proposal rows can be edited.', { id: 'same-error' })
  await waitFor(() =>
    expect(screen.getAllByText('Only pending proposal rows can be edited.')).toHaveLength(2)
  )
  expect(document.querySelectorAll('[data-sonner-toaster]')).toHaveLength(2)
})

it('overrides the upstream notification host while preserving the shared queue and individual dismissal', async () => {
  const { univer } = createUniver({
    locale: LocaleType.EN_US,
    locales: { [LocaleType.EN_US]: coreEnUS },
    presets: [workbookCorePreset(document.createElement('div'))],
  })
  try {
    const injector = univer.__getInjector()
    const parts = injector.get(IUIPartsService)
    const register = vi.spyOn(parts, 'registerComponent')
    const notifications = injector.get(INotificationService)
    expect(register).not.toHaveBeenCalled()
    expect(parts.getComponents(BuiltInUIPart.GLOBAL).size).toBe(0)
    render(<Toaster />)
    toast.error('Proposal save failed', { id: 'proposal-save', duration: Number.POSITIVE_INFINITY })
    const workbookToast = notifications.show({
      title: 'Workbook notice',
      type: 'warning',
      duration: Number.POSITIVE_INFINITY,
    })
    await waitFor(() => {
      expect(screen.getAllByText('Proposal save failed')).toHaveLength(1)
      expect(screen.getAllByText('Workbook notice')).toHaveLength(1)
      expect(screen.getByText('Workbook notice').closest('[data-sonner-toast]')).toHaveAttribute(
        'data-index',
        '0'
      )
      expect(
        screen.getByText('Proposal save failed').closest('[data-sonner-toast]')
      ).toHaveAttribute('data-index', '1')
    })
    expect(document.querySelectorAll('[data-sonner-toaster]')).toHaveLength(1)
    workbookToast.dispose()
    await waitFor(() => expect(screen.queryByText('Workbook notice')).not.toBeInTheDocument())
    expect(screen.getByText('Proposal save failed')).toBeInTheDocument()
  } finally {
    univer.dispose()
  }
})
