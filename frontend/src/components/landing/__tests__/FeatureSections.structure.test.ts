import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const landingDir = dirname(fileURLToPath(import.meta.url))
const componentDir = join(landingDir, '..')
const featureEntry = join(componentDir, 'FeatureSections.tsx')
const featureDir = join(componentDir, 'feature-sections')

describe('landing feature sections module boundaries', () => {
  it('keeps the legacy FeatureSections entrypoint as a thin compatibility barrel', () => {
    const entrySource = readFileSync(featureEntry, 'utf8')
    const entryLines = entrySource.split('\n').filter((line) => line.trim().length > 0)

    expect(entryLines.length).toBeLessThanOrEqual(20)
    expect(entrySource).toContain("from './feature-sections'")
    expect(entrySource).not.toContain('export function')
    expect(entrySource).not.toContain('<section')
  })

  it('splits public landing feature sections by responsibility', () => {
    const expectedModules = [
      'index.ts',
      'BooksSection.tsx',
      'budget/BudgetSection.tsx',
      'citation/CitationSpotlightSection.tsx',
      'team/TeamSection.tsx',
      'decision-modeling/TripExampleSection.tsx',
    ]

    for (const modulePath of expectedModules) {
      expect(existsSync(join(featureDir, modulePath)), modulePath).toBe(true)
    }
  })

  it('stores demo data in categorized TypeScript modules', () => {
    const expectedDataModules = [
      'affordability.ts',
      'budget.ts',
      'citation.ts',
      'decisionModeling.ts',
      'education.ts',
      'team.ts',
      'travel.ts',
    ]

    for (const modulePath of expectedDataModules) {
      const fullPath = join(featureDir, 'demo-data', modulePath)
      expect(existsSync(fullPath), modulePath).toBe(true)
      expect(readFileSync(fullPath, 'utf8').trim().length, modulePath).toBeGreaterThan(0)
    }
  })

  it('keeps feature section modules independent from the legacy mockData file', () => {
    const componentSources = collectFiles(featureDir, ['.ts', '.tsx']).map((filePath) => ({
      filePath,
      source: readFileSync(filePath, 'utf8'),
    }))

    for (const { filePath, source } of componentSources) {
      expect(source, filePath).not.toContain('mockData')
      expect(source, filePath).not.toContain('../../mockData')
    }
  })
})

function collectFiles(root: string, extensions: string[]): string[] {
  return readdirSync(root).flatMap((entry) => {
    const fullPath = join(root, entry)
    if (statSync(fullPath).isDirectory()) {
      return collectFiles(fullPath, extensions)
    }
    return extensions.some((extension) => fullPath.endsWith(extension)) ? [fullPath] : []
  })
}
