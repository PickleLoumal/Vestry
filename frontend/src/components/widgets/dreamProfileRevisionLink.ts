export const DREAM_PROFILE_PATH = '/settings/memory/dream'

const DREAM_PROFILE_REVISION_ID_REGEX =
  /((?:Dream\s+)?Profile\s+revision[^\n]*?\bRevision\s+ID\s*[:：]\s*)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b/gi

export const linkifyDreamProfileRevisionIds = (markdown: string): string =>
  markdown.replace(DREAM_PROFILE_REVISION_ID_REGEX, `$1[$2](${DREAM_PROFILE_PATH})`)
