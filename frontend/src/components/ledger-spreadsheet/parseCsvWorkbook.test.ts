import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CsvParseRequest, CsvParseResponse } from './csvWorkbook.worker'
import { parseCsvWorkbook } from './parseCsvWorkbook'

class WorkerTransport {
  static instances: WorkerTransport[] = []
  onmessage: ((event: MessageEvent<CsvParseResponse>) => void) | null = null
  onerror: ((event: ErrorEvent) => void) | null = null
  onmessageerror: (() => void) | null = null
  postMessage = vi.fn()
  terminate = vi.fn()
  constructor(
    readonly url: URL,
    readonly options: WorkerOptions
  ) {
    WorkerTransport.instances.push(this)
  }
}

beforeEach(() => {
  WorkerTransport.instances = []
  vi.stubGlobal('Worker', WorkerTransport)
})
afterEach(() => vi.unstubAllGlobals())

describe('CSV worker transport', () => {
  it('transfers the original bytes to the module worker and returns its exact result', async () => {
    const bytes = new TextEncoder().encode('id,amount\n001,42\n').buffer
    const controller = new AbortController()
    const remove = vi.spyOn(controller.signal, 'removeEventListener')
    const pending = parseCsvWorkbook(bytes, 'file-1', 'ledger.csv', controller.signal)
    const worker = WorkerTransport.instances[0]
    expect(worker.url.pathname).toMatch(/\/csvWorkbook.worker.ts$/)
    expect(worker.options).toEqual({ type: 'module' })
    expect(worker.postMessage).toHaveBeenCalledExactlyOnceWith(
      { bytes, id: 'file-1', name: 'ledger.csv' },
      [bytes]
    )
    const result: CsvParseResponse = {
      ok: true,
      text: 'id,amount\n001,42\n',
      csv: { workbook: { id: 'file-1' }, rowCount: 2, columnCount: 2 },
    }
    worker.onmessage?.({ data: result } as MessageEvent<CsvParseResponse>)
    await expect(pending).resolves.toBe(result)
    expect(worker.terminate).toHaveBeenCalledTimes(1)
    expect(remove).toHaveBeenCalledWith('abort', expect.any(Function))
    controller.abort()
    expect(worker.terminate).toHaveBeenCalledTimes(1)
  })

  it('aborts an active parse and never starts a worker for an already aborted preview', async () => {
    const controller = new AbortController()
    const pending = parseCsvWorkbook(new ArrayBuffer(0), 'id', 'file.csv', controller.signal)
    const reason = new DOMException('Preview switched', 'AbortError')
    controller.abort(reason)
    await expect(pending).rejects.toBe(reason)
    expect(WorkerTransport.instances[0].terminate).toHaveBeenCalledTimes(1)
    await expect(
      parseCsvWorkbook(new ArrayBuffer(0), 'id', 'file.csv', controller.signal)
    ).rejects.toBe(reason)
    expect(WorkerTransport.instances).toHaveLength(1)
  })

  it.each(['parse', 'runtime', 'message', 'transfer'] as const)(
    'rejects and disposes on %s failure',
    async (failure) => {
      if (failure === 'transfer') {
        // Install the throwing transport before parseCsvWorkbook posts the bytes.
        vi.stubGlobal(
          'Worker',
          class extends WorkerTransport {
            postMessage = vi.fn(() => {
              throw new Error('transfer failed')
            })
          }
        )
      }
      const pending = parseCsvWorkbook(
        new ArrayBuffer(0),
        'id',
        'file.csv',
        new AbortController().signal
      )
      const worker = WorkerTransport.instances[0]
      const error =
        failure === 'message' ? 'Unable to read CSV worker result.' : `${failure} failed`
      if (failure === 'parse')
        worker.onmessage?.({
          data: { ok: false, error },
        } as MessageEvent<CsvParseResponse>)
      if (failure === 'runtime') worker.onerror?.({ message: error } as ErrorEvent)
      if (failure === 'message') worker.onmessageerror?.()
      await expect(pending).rejects.toThrow(error)
      expect(worker.terminate).toHaveBeenCalledTimes(1)
    }
  )
})

it('the real worker decodes and preserves literal cells, precision and formula-like text', async () => {
  const workerScope = {
    onmessage: null as ((event: MessageEvent<CsvParseRequest>) => void) | null,
    postMessage: vi.fn(),
  }
  vi.stubGlobal('self', workerScope)
  await import('./csvWorkbook.worker')
  const text = 'id,amount,note\n001,9007199254740993,=SUM(A1)\n'
  workerScope.onmessage?.({
    data: {
      bytes: new TextEncoder().encode(text).buffer,
      id: 'id',
      name: 'file.csv',
    },
  } as MessageEvent<CsvParseRequest>)
  const result = workerScope.postMessage.mock.calls[0][0] as Extract<CsvParseResponse, { ok: true }>
  expect(result.ok).toBe(true)
  expect(result.text).toBe(text)
  expect(result.csv.workbook.sheets?.csv.cellData?.[1]).toEqual({
    0: { v: '001', t: 1 },
    1: { v: '9007199254740993', t: 1 },
    2: { v: '=SUM(A1)', t: 1 },
  })
})
