import { describe, expect, it } from 'vitest'
import { CHANGELOG_DATA } from './data'

const PRODUCT_VERSIONS = [
  '0.1.0',
  '0.1.1',
  '0.1.5',
  '0.1.6',
  '0.1.7',
  '0.1.8',
  '0.1.9',
  '0.1.10',
  '0.1.11',
  '0.1.12',
  '0.1.16',
  '0.1.17',
  '0.1.18',
  '0.1.19',
  '0.1.20',
  '0.1.21',
  '0.1.22',
  '0.1.23',
  '0.1.45',
  '0.1.46',
  '0.1.49',
  '0.1.50',
  '0.1.51',
  '0.1.52',
  '0.1.53',
  '0.1.55',
  '0.1.59',
  '0.1.63',
  '0.1.64',
  '0.1.65',
  '0.1.66',
  '0.1.67',
  '0.1.68',
  '0.1.69',
  '0.1.70',
  '0.2.0',
  '0.2.1',
  '0.2.2',
  '0.2.3',
  '0.2.4',
  '0.2.5',
  '0.2.6',
  '0.2.7',
  '0.2.8',
  '0.2.9',
  '0.2.91',
  '0.2.92',
  '0.2.93',
  '0.2.94',
  '0.2.95',
  '0.2.96',
  '0.2.97',
  '0.2.98',
  '0.2.99',
  '0.3.0',
  '0.3.1',
  '0.3.2',
  '0.3.3',
  '0.3.31',
  '0.3.32',
  '0.4.0',
  '0.4.1',
  '0.4.2',
  '0.4.21',
  '0.5.0',
  '0.5.1',
  '0.5.2',
  '0.5.21',
  '0.5.22',
  '0.5.23',
  '0.5.24',
  '0.5.25',
  '0.5.26',
  '0.5.27',
  '0.5.28',
  '0.5.29',
  '0.5.30',
  '0.5.40',
  '0.5.41',
  '0.5.45',
  '0.5.46',
  '0.5.47',
  '0.5.48',
  '0.5.49',
  '0.5.50',
] as const

const NON_PRODUCT_VERSIONS = [
  // Hosted deployment and migration-only tags.
  '0.1.2',
  '0.1.3',
  '0.1.4',
  // Superseded mixed integration, attribution, and rollback tags. Their stable
  // product changes are recorded under v0.1.16 and v0.1.17.
  '0.1.13',
  '0.1.14',
  '0.1.15',
  // Fundraising, business-plan, market-research, and internal analytics tags.
  '0.1.24',
  '0.1.25',
  '0.1.26',
  '0.1.27',
  '0.1.28',
  '0.1.29',
  '0.1.30',
  '0.1.31',
  '0.1.32',
  '0.1.33',
  '0.1.34',
  '0.1.35',
  '0.1.36',
  '0.1.37',
  '0.1.38',
  '0.1.39',
  '0.1.40',
  '0.1.41',
  '0.1.42',
  '0.1.43',
  '0.1.44',
  // Public-bundle boundary and its immediate revert; no stable app capability.
  '0.1.47',
  '0.1.48',
  // Desktop build, signing, packaging, and publication-only tags.
  '0.1.54',
  '0.1.56',
  '0.1.57',
  '0.1.58',
  '0.1.60',
  '0.1.61',
  '0.1.62',
] as const

const NARRATIVE_RELEASES = [
  '0.1.0',
  '0.1.18',
  '0.1.19',
  '0.1.20',
  '0.1.22',
  '0.1.46',
  '0.1.50',
  '0.1.51',
  '0.1.52',
  '0.1.53',
  '0.1.63',
  '0.1.64',
  '0.1.66',
  '0.1.67',
  '0.1.68',
  '0.1.69',
  '0.2.0',
  '0.2.1',
  '0.2.2',
  '0.2.3',
  '0.2.4',
  '0.2.5',
  '0.2.6',
  '0.2.7',
  '0.2.8',
  '0.2.9',
  '0.2.91',
  '0.2.92',
] as const

const MINIMUM_ITEMS_BY_RELEASE: Record<string, number> = {
  '0.1.0': 60,
  '0.1.1': 2,
  '0.1.5': 3,
  '0.1.6': 3,
  '0.1.7': 6,
  '0.1.8': 2,
  '0.1.9': 1,
  '0.1.10': 3,
  '0.1.11': 5,
  '0.1.12': 9,
  '0.1.16': 5,
  '0.1.17': 4,
  '0.1.18': 13,
  '0.1.19': 13,
  '0.1.20': 15,
  '0.1.21': 4,
  '0.1.22': 15,
  '0.1.23': 4,
  '0.1.45': 11,
  '0.1.46': 22,
  '0.1.49': 12,
  '0.1.50': 49,
  '0.1.51': 44,
  '0.1.52': 48,
  '0.1.53': 64,
  '0.1.55': 3,
  '0.1.59': 21,
  '0.1.63': 36,
  '0.1.64': 26,
  '0.1.65': 24,
  '0.1.66': 32,
  '0.1.67': 60,
  '0.1.68': 59,
  '0.1.69': 46,
  '0.1.70': 4,
  '0.2.0': 62,
  '0.2.1': 36,
  '0.2.2': 43,
  '0.2.3': 43,
  '0.2.4': 26,
  '0.2.5': 50,
  '0.2.6': 4,
  '0.2.7': 25,
  '0.2.8': 46,
  '0.2.9': 25,
  '0.2.91': 20,
  '0.2.92': 27,
  '0.2.93': 6,
  '0.2.94': 28,
  '0.2.95': 27,
}

describe('product changelog data', () => {
  it('covers every user-visible product release in chronological order', () => {
    expect(CHANGELOG_DATA.map((entry) => entry.version)).toEqual(PRODUCT_VERSIONS)
    expect(new Set(CHANGELOG_DATA.map((entry) => entry.version)).size).toBe(CHANGELOG_DATA.length)

    const timestamps = CHANGELOG_DATA.map((entry) => Date.parse(entry.date))
    expect(timestamps.every(Number.isFinite)).toBe(true)
    expect(timestamps).toEqual([...timestamps].sort((left, right) => left - right))
  })

  it('classifies all 121 released or prepared versions as product or non-product', () => {
    const classifiedVersions = new Set([...PRODUCT_VERSIONS, ...NON_PRODUCT_VERSIONS])

    expect(classifiedVersions.size).toBe(121)
    expect(
      PRODUCT_VERSIONS.some((version) => NON_PRODUCT_VERSIONS.includes(version as never))
    ).toBe(false)
  })

  it('keeps every release useful and structurally complete', () => {
    for (const entry of CHANGELOG_DATA) {
      expect(entry.title.trim().length).toBeGreaterThan(0)
      expect(entry.description.trim().length).toBeGreaterThan(0)
      expect(entry.tags.length).toBeGreaterThan(0)
      expect(entry.groups.length).toBeGreaterThan(0)
      expect(entry.groups.every((changeGroup) => changeGroup.items.length > 0)).toBe(true)
      expect(
        entry.groups.every((changeGroup) =>
          changeGroup.items.every(
            (changeItem) =>
              changeItem.title.trim().length > 0 && changeItem.description.trim().length > 0
          )
        )
      ).toBe(true)

      const itemTitles = entry.groups.flatMap((changeGroup) =>
        changeGroup.items.map((changeItem) => changeItem.title)
      )
      expect(new Set(itemTitles).size, `v${entry.version} has duplicate item titles`).toBe(
        itemTitles.length
      )
    }
  })

  it('keeps major launches narrative and the full history detailed', () => {
    const itemCount = CHANGELOG_DATA.reduce(
      (releaseTotal, entry) =>
        releaseTotal +
        entry.groups.reduce((groupTotal, changeGroup) => groupTotal + changeGroup.items.length, 0),
      0
    )

    expect(itemCount).toBeGreaterThanOrEqual(970)

    for (const version of NARRATIVE_RELEASES) {
      const entry = CHANGELOG_DATA.find((candidate) => candidate.version === version)
      const entryItemCount = entry?.groups.reduce(
        (total, changeGroup) => total + changeGroup.items.length,
        0
      )

      expect(entry, `Missing narrative release v${version}`).toBeDefined()
      expect(
        entry?.description.length,
        `v${version} needs a narrative introduction`
      ).toBeGreaterThan(160)
      expect(entryItemCount, `v${version} needs detailed release notes`).toBeGreaterThanOrEqual(4)
    }

    for (const [version, minimumItems] of Object.entries(MINIMUM_ITEMS_BY_RELEASE)) {
      const entry = CHANGELOG_DATA.find((candidate) => candidate.version === version)
      const entryItemCount = entry?.groups.reduce(
        (total, changeGroup) => total + changeGroup.items.length,
        0
      )

      expect(entryItemCount, `v${version} lost release detail`).toBeGreaterThanOrEqual(minimumItems)
    }
  })

  it('does not publish fundraising or investor material', () => {
    const publicCopy = JSON.stringify(CHANGELOG_DATA)

    expect(publicCopy).not.toMatch(
      /fundraising|investor|business plan|pitch deck|pre-seed|data room|\bTAM\b|\bSAM\b|\bSOM\b/i
    )
  })
})
