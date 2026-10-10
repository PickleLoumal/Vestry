import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { HoldingsTable } from './holdings-table'

const sourceStyles = readFileSync(
  resolve(process.cwd(), 'src/components/ui/holdings-table.css'),
  'utf8'
)

describe('HoldingsTable reference surface', () => {
  it('keeps reference type and row metrics fixed instead of enlarging them with the workspace', () => {
    expect(sourceStyles).toContain('--holdings-unit: 1px')
    expect(sourceStyles).not.toContain('cqw')
    expect(sourceStyles).toContain('font-size: var(--vestry-type-normal-size)')
    expect(sourceStyles).toContain('font-size: var(--vestry-type-small-size)')
    expect(sourceStyles).toContain('height: calc(var(--holdings-unit) * 50)')
    expect(sourceStyles).toContain('background: var(--card)')
    expect(sourceStyles).toContain('prefers-reduced-motion')
  })

  it('has one real table and one keyboard-accessible horizontal scrollport', () => {
    render(
      <HoldingsTable label="Accounts table">
        <tbody>
          <tr>
            <td>Cash</td>
          </tr>
        </tbody>
      </HoldingsTable>
    )
    const table = screen.getByRole('table', { name: 'Accounts table' })
    expect(table.parentElement).toBe(screen.getByRole('region'))
    expect(table.parentElement).toHaveAttribute('tabindex', '0')
    expect(table.closest('.vestry-data-table')).toHaveClass('rounded-[18px]', 'bg-card')
    expect(table).toHaveTextContent('Cash')
  })
})
