import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import tailwind from '@tailwindcss/postcss'
import postcss from 'postcss'
import { expect, it } from 'vitest'

it('generates actual document CSS for heading hierarchy and list markers', async () => {
  const from = resolve('src/index.css')
  const css = await readFile(from, 'utf8')
  const { root } = await postcss([tailwind()]).process(css, { from })
  const declarations: string[] = []
  root.walkRules((rule) => {
    if (!rule.selector.includes(':where(')) return
    let selectors = rule.selector
    let parent = rule.parent
    while (parent) {
      if (parent.type === 'rule') selectors = `${parent.selector} ${selectors}`
      parent = parent.parent
    }
    if (!selectors.includes('.prose')) return
    rule.walkDecls((declaration) => {
      declarations.push(`${selectors} ${declaration.prop}: ${declaration.value}`)
    })
  })
  expect(declarations.some((line) => line.includes(':where(h1)') && line.includes('font-size:'))).toBe(true)
  expect(declarations.some((line) => line.includes(':where(h2)') && line.includes('margin-top:'))).toBe(true)
  expect(declarations.some((line) => line.includes(':where(ul)') && line.includes('list-style-type: disc'))).toBe(true)
  expect(declarations.some((line) => line.includes(':where(ol)') && line.includes('list-style-type: decimal'))).toBe(true)
}, 20_000)
