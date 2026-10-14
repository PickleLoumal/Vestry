import { csvWorkbook, decodeCsv } from './csvWorkbook'

export type CsvParseRequest = { bytes: ArrayBuffer; id: string; name: string }
export type CsvParseResponse =
  | { ok: true; text: string; csv: ReturnType<typeof csvWorkbook> }
  | { ok: false; error: string }

self.onmessage = ({ data }: MessageEvent<CsvParseRequest>) => {
  try {
    const text = decodeCsv(new Uint8Array(data.bytes))
    self.postMessage({ ok: true, text, csv: csvWorkbook(text, data.id, data.name) } satisfies CsvParseResponse)
  } catch (error) {
    self.postMessage({ ok: false, error: error instanceof Error ? error.message : 'Unable to parse CSV.' } satisfies CsvParseResponse)
  }
}
