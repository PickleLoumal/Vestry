import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { PUBLIC_SITE_ROUTE_PATHS } from './publicRoutes'

type VercelRewrite = {
  source: string
  destination: string
}

type VercelConfig = {
  buildCommand?: string
  outputDirectory?: string
  rewrites?: VercelRewrite[]
}

const config = JSON.parse(
  readFileSync(resolve(__dirname, '../vercel.json'), 'utf8')
) as VercelConfig

describe('Vercel public site deployment boundary', () => {
  it('uses the public-only Vite build on Vercel', () => {
    expect(config.buildCommand).toBe('npm run build:public')
    expect(config.outputDirectory).toBe('dist')
  })

  it('only rewrites landing-owned pages into the public SPA', () => {
    const rewrites = config.rewrites ?? []

    expect(rewrites.map((rewrite) => rewrite.source)).toEqual([...PUBLIC_SITE_ROUTE_PATHS])
    expect(rewrites.every((rewrite) => rewrite.destination === '/index.html')).toBe(true)
    expect(rewrites.map((rewrite) => rewrite.source)).not.toEqual(
      expect.arrayContaining(['/chat', '/overview', '/budgeting', '/transactions'])
    )
  })
})
