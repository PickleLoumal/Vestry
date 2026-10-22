import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { VestrySearchableSelection, VestrySelection } from './vestry-selection-menu'

it('keeps unchanged shared options mounted without rebuilding their labels for each keystroke', () => {
  const readLabel = vi.fn((i: number) => `Option ${i}`)
  const options = Array.from({length:200}, (_,i) => ({value:`item-${i}`,get label(){return readLabel(i)}}))
  const onValueChange=vi.fn()
  render(<VestrySearchableSelection ariaLabel="Choose option" options={options} onValueChange={onValueChange} searchPlaceholder="Search options" />)
  fireEvent.click(screen.getByRole('combobox',{name:'Choose option'}))
  const row=screen.getByRole('button',{name:'Option 199'})
  const input=screen.getByRole('textbox',{name:'Search options'})
  readLabel.mockClear()
  for (const value of ['o','op','opt']) fireEvent.change(input,{target:{value}})
  expect(readLabel).not.toHaveBeenCalled()
  expect(screen.getByRole('button',{name:'Option 199'})).toBe(row)
  fireEvent.click(row)
  expect(onValueChange).toHaveBeenCalledWith('item-199')
})

it('does not construct closed standard option rows and refreshes changed option data', () => {
  const label=vi.fn(()=>'Original')
  const options=[{value:'a',get label(){return label()}}]
  const change=vi.fn()
  const {rerender}=render(<VestrySelection ariaLabel="Choose" options={options} onValueChange={change} />)
  expect(label).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('combobox',{name:'Choose'}))
  expect(screen.getByRole('button',{name:'Original'})).toBeInTheDocument()
  rerender(<VestrySelection ariaLabel="Choose" options={[{value:'a',label:'Updated',disabled:true}]} onValueChange={change} />)
  expect(screen.getByRole('button',{name:'Updated'})).toBeDisabled()
})
