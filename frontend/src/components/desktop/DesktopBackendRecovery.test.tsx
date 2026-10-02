import type { DesktopBackendStatus } from '@/types/vestry-desktop'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DesktopBackendRecovery } from './DesktopBackendRecovery'

vi.mock('@/lib/telemetry', () => ({ captureTelemetryError: vi.fn() }))

const status = (state: DesktopBackendStatus['state']): DesktopBackendStatus => ({
  state,
  apiPort: 58512,
  pgPort: null,
  pid: null,
  lastError: null,
})
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: Error) => void
  const promise = new Promise<T>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}

describe('DesktopBackendRecovery', () => {
  let publish: (value: DesktopBackendStatus) => void
  const getBackendStatus = vi.fn()
  const restartBackend = vi.fn()
  const unsubscribe = vi.fn()
  let client: QueryClient

  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    getBackendStatus.mockReset().mockResolvedValue(status('ready'))
    restartBackend.mockReset()
    unsubscribe.mockReset()
    window.vestryDesktop = {
      getBackendStatus,
      restartBackend,
      onBackendEvent: (callback: typeof publish) => {
        publish = callback
        return unsubscribe
      },
    } as never
  })
  afterEach(() => {
    client.clear()
    window.vestryDesktop = undefined
  })

  function mount(children?: React.ReactNode) {
    return render(
      <QueryClientProvider client={client}>
        <DesktopBackendRecovery />
        {children}
      </QueryClientProvider>
    )
  }

  it('recovers a failed backend, preserves drafts and refreshes active reads only once', async () => {
    const read = vi.fn().mockResolvedValue('fresh')
    function Page() {
      useQuery({ queryKey: ['accounts'], queryFn: read, staleTime: Number.POSITIVE_INFINITY })
      return <input aria-label="Draft" defaultValue="keep me" />
    }
    const result = mount(<Page />)
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1))
    act(() => publish(status('failed')))
    const recovery = deferred<DesktopBackendStatus>()
    restartBackend.mockReturnValue(recovery.promise)
    fireEvent.click(screen.getByRole('button', { name: 'Reconnect' }))
    act(() => publish(status('starting')))
    expect(screen.getByRole('button', { name: 'Reconnecting…' })).toBeDisabled()
    await act(async () => {
      publish(status('ready'))
      recovery.resolve(status('ready'))
    })
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(screen.getByLabelText('Draft')).toHaveValue('keep me')
    expect(read).toHaveBeenCalledTimes(2)
    expect(restartBackend).toHaveBeenCalledTimes(1)
    result.unmount()
    expect(unsubscribe).toHaveBeenCalledTimes(1)
  })

  it('ignores an initial ready snapshot that arrives after a failure event', async () => {
    const snapshot = deferred<DesktopBackendStatus>()
    getBackendStatus.mockReturnValue(snapshot.promise)
    mount()
    act(() => publish(status('failed')))
    await act(async () => snapshot.resolve(status('ready')))
    expect(screen.getByRole('button', { name: 'Reconnect' })).toBeEnabled()
  })

  it('allows another attempt after restart rejects, even if the last status is starting', async () => {
    getBackendStatus.mockResolvedValue(status('failed'))
    mount()
    const recovery = deferred<DesktopBackendStatus>()
    restartBackend.mockReturnValue(recovery.promise)
    fireEvent.click(await screen.findByRole('button', { name: 'Reconnect' }))
    act(() => publish(status('starting')))
    await act(async () => recovery.reject(new Error('timed out')))
    expect(screen.getByRole('button', { name: 'Reconnect' })).toBeEnabled()
    restartBackend.mockResolvedValue(status('ready'))
    fireEvent.click(screen.getByRole('button', { name: 'Reconnect' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(restartBackend).toHaveBeenCalledTimes(2)
  })

  it('cannot dismiss the interruption with Escape and does not restart automatically', async () => {
    getBackendStatus.mockResolvedValue(status('failed'))
    mount()
    const dialog = await screen.findByRole('alertdialog')
    fireEvent.keyDown(dialog, { key: 'Escape' })
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(restartBackend).not.toHaveBeenCalled()
  })

  it('does nothing outside Electron', () => {
    window.vestryDesktop = undefined
    mount()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(getBackendStatus).not.toHaveBeenCalled()
  })
})
