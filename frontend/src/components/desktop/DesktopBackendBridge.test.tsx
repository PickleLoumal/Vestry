import { captureTelemetryError } from '@/lib/telemetry'
import type { DesktopBackendStatus } from '@/types/vestry-desktop'
import { QueryClient, QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DesktopBackendBridge } from './DesktopBackendBridge'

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

describe('DesktopBackendBridge', () => {
  let publish: (value: DesktopBackendStatus) => void
  const getBackendStatus = vi.fn()
  const unsubscribe = vi.fn()
  let client: QueryClient

  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    getBackendStatus.mockReset().mockResolvedValue(status('ready'))
    unsubscribe.mockReset()
    window.vestryDesktop = {
      getBackendStatus,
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
        <DesktopBackendBridge />
        {children}
      </QueryClientProvider>
    )
  }

  it.each(['stopped', 'failed'] as const)(
    'keeps the page usable through %s and refreshes reads once on recovery without replaying writes',
    async (interruption) => {
      const read = vi.fn().mockResolvedValue('fresh')
      const write = vi.fn().mockRejectedValue(new Error('Connection lost after sending'))
      function Page() {
        useQuery({ queryKey: ['accounts'], queryFn: read, staleTime: Number.POSITIVE_INFINITY })
        const save = useMutation({ mutationFn: write, retry: false })
        return (
          <>
            <input aria-label="Draft" defaultValue="keep me" />
            <button type="button" onClick={() => save.mutate()}>
              Save
            </button>
            {save.isError && <span>Save failed</span>}
          </>
        )
      }
      const result = mount(<Page />)
      await waitFor(() => expect(read).toHaveBeenCalledTimes(1))
      fireEvent.click(screen.getByRole('button', { name: 'Save' }))
      await screen.findByText('Save failed')
      act(() => publish(status(interruption)))
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Reconnect' })).not.toBeInTheDocument()
      fireEvent.change(screen.getByLabelText('Draft'), { target: { value: 'still editable' } })
      act(() => publish(status('starting')))
      expect(read).toHaveBeenCalledTimes(1)
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      await act(async () => {
        publish(status('ready'))
      })
      await waitFor(() => expect(read).toHaveBeenCalledTimes(2))
      await act(async () => {
        publish(status('ready'))
      })
      expect(read).toHaveBeenCalledTimes(2)
      expect(write).toHaveBeenCalledTimes(1)
      expect(screen.getByLabelText('Draft')).toHaveValue('still editable')
      result.unmount()
      expect(unsubscribe).toHaveBeenCalledTimes(1)
    }
  )

  it('does not treat an initial ready snapshot or repeated ready events as recovery', async () => {
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    mount()
    await act(async () => {})
    act(() => publish(status('ready')))
    expect(invalidate).not.toHaveBeenCalled()
  })

  it('ignores a stale initial snapshot after an event and refreshes only when readiness returns', async () => {
    const snapshot = deferred<DesktopBackendStatus>()
    getBackendStatus.mockReturnValue(snapshot.promise)
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    mount()
    act(() => publish(status('failed')))
    await act(async () => snapshot.resolve(status('ready')))
    expect(invalidate).not.toHaveBeenCalled()
    act(() => publish(status('ready')))
    expect(invalidate).toHaveBeenCalledTimes(1)
  })

  it('refreshes after mounting during a backend restart', async () => {
    getBackendStatus.mockResolvedValue(status('starting'))
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    mount()
    await act(async () => {})
    act(() => publish(status('ready')))
    expect(invalidate).toHaveBeenCalledTimes(1)
  })

  it('retains status-read diagnostics without blocking the page', async () => {
    const error = new Error('IPC unavailable')
    getBackendStatus.mockRejectedValue(error)
    const result = mount()
    await waitFor(() =>
      expect(captureTelemetryError).toHaveBeenCalledWith(error, 'desktop_backend_status_failed')
    )
    expect(result.container).toBeEmptyDOMElement()
  })

  it('unsubscribes and ignores a pending status read after unmount', async () => {
    const snapshot = deferred<DesktopBackendStatus>()
    getBackendStatus.mockReturnValue(snapshot.promise)
    const result = mount()
    result.unmount()
    await act(async () => snapshot.reject(new Error('IPC closed')))
    expect(unsubscribe).toHaveBeenCalledTimes(1)
    expect(captureTelemetryError).not.toHaveBeenCalled()
  })

  it('does nothing outside Electron', () => {
    window.vestryDesktop = undefined
    const result = mount()
    expect(result.container).toBeEmptyDOMElement()
    expect(getBackendStatus).not.toHaveBeenCalled()
  })
})
