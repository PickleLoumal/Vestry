import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { CategoryPicker } from './CategoryPicker'
import type { CategoryRecord } from '@/features/categories/types'

it('reuses matching rows and indexes text once across search and clearing', () => {
 const categories:CategoryRecord[]=Array.from({length:240},(_,i)=>({id:`c-${i}`,name:`Category ${i}`,full_path:`Category ${i}`,depth:0,is_leaf:true,type:'expense',sort_order:i}))
 const lower=vi.spyOn(String.prototype,'toLocaleLowerCase')
 const {container}=render(<CategoryPicker categories={categories} value="" onValueChange={()=>{}} />)
 fireEvent.click(container.querySelector('button')!)
 const input=screen.getByRole('textbox',{name:'Search categories'})
 const row=screen.getByRole('button',{name:'Category 239'})
 const icon=row.querySelector('svg')
 lower.mockClear()
 for(const value of ['c','ca','cat','cate']) fireEvent.change(input,{target:{value}})
 expect(lower.mock.calls.length).toBe(4)
 expect(screen.getByRole('button',{name:'Category 239'})).toBe(row)
 expect(row.querySelector('svg')).toBe(icon)
 fireEvent.change(input,{target:{value:''}})
 expect(screen.getByRole('button',{name:'Category 239'})).toBe(row)
 expect(screen.getByRole('button',{name:'Category 239'})).toBeInTheDocument()
 lower.mockRestore()
})
