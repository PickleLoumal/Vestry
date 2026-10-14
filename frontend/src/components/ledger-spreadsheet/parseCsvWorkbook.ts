import type { CsvParseResponse } from './csvWorkbook.worker'

/** Transfer verified bytes, and cancel parsing when its preview is disposed. */
export function parseCsvWorkbook(bytes: ArrayBuffer, id: string, name: string, signal: AbortSignal) {
  return new Promise<Extract<CsvParseResponse, { ok: true }>>((resolve, reject) => {
    signal.throwIfAborted()
    const worker = new Worker(new URL('./csvWorkbook.worker.ts', import.meta.url), { type: 'module' })
    const dispose = () => {
      signal.removeEventListener('abort', abort)
      worker.terminate()
    }
    const abort = () => { dispose(); reject(signal.reason) }
    signal.addEventListener('abort', abort, { once: true })
    worker.onmessage = ({ data }: MessageEvent<CsvParseResponse>) => {
      dispose()
      if (data.ok) resolve(data)
      else reject(new Error(data.error))
    }
    worker.onerror = (event) => { dispose(); reject(new Error(event.message)) }
    worker.onmessageerror = () => { dispose(); reject(new Error('Unable to read CSV worker result.')) }
    try {
      worker.postMessage({ bytes, id, name }, [bytes])
    } catch (error) {
      dispose()
      reject(error)
    }
  })
}
