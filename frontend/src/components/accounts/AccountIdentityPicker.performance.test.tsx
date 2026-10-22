import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { AccountIdentityMenuContent } from './AccountIdentityPicker'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import type { AccountOption } from '@/components/transactions/types'

it('reuses account rows and search entries without rebuilding thumbnails on every input', () => {
  const readName=vi.fn((i:number)=>`Account ${i}`)
  const accounts:AccountOption[]=Array.from({length:30},(_,i)=>({id:`account-${i}`,get name(){return readName(i)},type:'asset',currency_code:'HKD',current_balance:0}))
  const select=vi.fn()
  render(<Popover defaultOpen><PopoverTrigger>Open accounts</PopoverTrigger><AccountIdentityMenuContent value="" searchable accounts={accounts} onSelect={select} /></Popover>)
  const row=screen.getByRole('button',{name:'Account 29'})
  const input=screen.getByRole('textbox',{name:'Search accounts'})
  readName.mockClear()
  for(const value of ['a','ac','acc']) fireEvent.change(input,{target:{value}})
  expect(readName).not.toHaveBeenCalled()
  expect(screen.getByRole('button',{name:'Account 29'})).toBe(row)
  fireEvent.click(row)
  expect(select).toHaveBeenCalledWith(accounts[29])
})
