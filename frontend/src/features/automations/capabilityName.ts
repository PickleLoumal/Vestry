export function humanizeToolName(toolName: string) {
  return toolName.replace(/[_-]+/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase()).replace(/\bVql\b/g, 'VQL')
}
