import { customFetch } from '@/shared/api/fetcher'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CsvImportPage } from '.'

vi.mock('@/shared/api/fetcher', () => ({ customFetch: vi.fn() }))

describe('CsvImportPage', () => {
  it('uploads a CSV and renders its durable import session', async () => {
    vi.mocked(customFetch).mockResolvedValue({
      id: 'import-1',
      filename: 'statement.csv',
      status: 'queued',
      version: 1,
      counts: {
        total: 0,
        importable: 0,
        included: 0,
        excluded: 0,
        duplicates: 0,
        exceptions: 0,
      },
      progress: { stage: 'upload', completed: 0, total: 1, percent: 0 },
      created_at: '2026-07-11T00:00:00Z',
      updated_at: '2026-07-11T00:00:00Z',
    })
    render(<CsvImportPage />)
    const input = screen.getByLabelText('CSV file')
    const file = new File(['Date,Amount\n2026-07-01,-42'], 'statement.csv', {
      type: 'text/csv',
    })

    fireEvent.change(input, { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload and analyze' }))

    expect(await screen.findByRole('heading', { name: 'statement.csv' })).toBeInTheDocument()
    await waitFor(() => expect(customFetch).toHaveBeenCalled())
  })
})
