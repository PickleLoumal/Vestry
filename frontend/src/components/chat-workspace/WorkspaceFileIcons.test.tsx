import { render } from '@testing-library/react'
import { beforeEach, expect, it } from 'vitest'
import { WorkspaceIcon, workspaceFileIcon } from './WorkspaceChrome'
import { ICON_STYLE_STORAGE_KEY } from '@/components/icons/iconStylePreference'
beforeEach(() => localStorage.clear())
it('renders CSV and PDF as inline Vestry artwork', () => {
  const {container}=render(<><WorkspaceIcon name={workspaceFileIcon({name:'export.csv',mediaType:'text/csv'})}/><WorkspaceIcon name={workspaceFileIcon({name:'statement.pdf',mediaType:'application/pdf'})}/></>)
  expect(container.querySelector('[data-vestry-icon="ui_file_csv"] path')).not.toBeNull()
  expect(container.querySelector('[data-vestry-icon="ui_file_pdf"] path')).not.toBeNull()
  expect(container.querySelector('img,image')).toBeNull()
  expect(workspaceFileIcon({name:'book.xlsx',mediaType:''})).toBe('spreadsheet')
})
it('retains Classic file artwork', () => {
  localStorage.setItem(ICON_STYLE_STORAGE_KEY,'classic')
  const {container}=render(<><WorkspaceIcon name="csv"/><WorkspaceIcon name="pdf"/></>)
  expect(container.querySelector('[data-vestry-icon]')).toBeNull()
  expect(container.querySelectorAll('svg')).toHaveLength(2)
})
it('uses a theme-inheriting mono CSV and migrated workspace source and JSON symbols', () => {
  const { container } = render(<><WorkspaceIcon name="csv"/><WorkspaceIcon name="json"/><WorkspaceIcon name="memory"/><WorkspaceIcon name="conversation"/></>)
  const csv = container.querySelector('[data-vestry-icon="ui_file_csv"]')!
  expect(csv).toHaveAttribute('data-vestry-mode', 'monochrome')
  expect(csv.className.baseVal).not.toContain('text-[')
  expect(csv.querySelectorAll('[stroke="currentColor"]').length).toBeGreaterThan(0)
  expect(csv.querySelector('[stroke^="url("], [fill^="url("]')).toBeNull()
  for (const name of ['ui_file_json', 'ui_book_open', 'social']) {
    expect(container.querySelector(`[data-vestry-icon="${name}"] path`)).not.toBeNull()
  }
})
