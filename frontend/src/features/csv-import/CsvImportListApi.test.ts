import { customFetch } from '@/shared/api/fetcher'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { listCsvImports } from './api'

vi.mock('@/shared/api/fetcher', () => ({
  customFetch: vi.fn(),
}))

describe('listCsvImports', () => {
  beforeEach(() => {
    vi.mocked(customFetch).mockReset()
  })

  it('loads durable import history from the owner-scoped collection endpoint', async () => {
    const sessions = [
      {
        id: 'import-committed',
        filename: 'june.csv',
        status: 'committed',
      },
    ]
    const controller = new AbortController()
    vi.mocked(customFetch).mockResolvedValue(sessions)

    await expect(listCsvImports(controller.signal)).resolves.toBe(sessions)
    expect(customFetch).toHaveBeenCalledWith('/imports', { method: 'GET' }, controller.signal)
  })
})
