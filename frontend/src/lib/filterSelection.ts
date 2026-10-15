/** Shared set-style toggle for multi-value filter menus. */
export function toggleFilterSelection<T extends string>(values: readonly T[], value: T): T[] {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value]
}
