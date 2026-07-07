function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function normalizeSectionLabel(markdown: string, label: string): string {
  const escaped = escapeRegExp(label)
  return markdown
    .replace(new RegExp(`([^\\n])[ \\t]*\\*\\*${escaped}:\\*\\*`, 'g'), `$1\n\n**${label}:**`)
    .replace(new RegExp(`(^|\\n)[ \\t]*\\*\\*${escaped}:\\*\\*`, 'g'), `$1**${label}:**`)
    .replace(new RegExp(`([^\\n*])[ \\t]+${escaped}:`, 'g'), `$1\n\n**${label}:**`)
    .replace(new RegExp(`([^\\n*])${escaped}:`, 'g'), `$1\n\n**${label}:**`)
    .replace(new RegExp(`(^|\\n)[ \\t]*${escaped}:`, 'g'), `$1**${label}:**`)
}

export function normalizeMemoryMarkdown(body: string): string {
  return normalizeSectionLabel(
    normalizeSectionLabel(body.replace(/\\n/g, '\n'), 'Why'),
    'How to apply'
  ).replace(/\n{3,}/g, '\n\n')
}
