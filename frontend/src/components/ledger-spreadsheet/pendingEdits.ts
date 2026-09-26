// The existing floating confirmation must finish the open workbook's edits first.
// This holds lifecycle callbacks, not a second copy of the proposal data.
const editors = new Map<string, () => Promise<number>>()

export function registerLedgerEditor(groupId: string, flush: () => Promise<number>) {
  editors.set(groupId, flush)
  return () => {
    if (editors.get(groupId) === flush) editors.delete(groupId)
  }
}

export async function flushLedgerEditor(groupId: string, version: number): Promise<number> {
  return editors.get(groupId)?.() ?? version
}
