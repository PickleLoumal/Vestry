/**
 * Shared visual contract for the live Markdown preview and the canonical
 * AnswerDocument renderer. Keeping these as element-level tokens prevents the
 * preview from changing typography or table geometry when the typed document
 * replaces it.
 */
export const answerPresentation = {
  article:
    'vestry-type-normal vestry-text-primary min-w-0 max-w-none [font-family:var(--font-family-sans)]',
  paragraph: 'vestry-type-normal vestry-text-primary mb-4 last:mb-0',
  heading1: 'vestry-type-title vestry-text-primary mb-5 mt-10 first:mt-0',
  heading2: 'vestry-type-title vestry-text-primary mb-4 mt-8 first:mt-0',
  heading3: 'vestry-type-title vestry-text-primary mb-3 mt-7 first:mt-0',
  heading4: 'vestry-type-title vestry-text-secondary mb-2 mt-6 first:mt-0',
  link: 'vestry-text-primary underline decoration-zinc-300 underline-offset-4 transition-colors hover:decoration-zinc-900',
  inlineCode: 'rounded bg-zinc-100 px-1 py-0.5 font-mono text-[0.88em] text-zinc-800',
  codeBlock:
    'my-5 overflow-x-auto rounded-xl border border-strong bg-inverse p-4 font-mono text-[12px] leading-5 text-inverse-foreground [&_code]:rounded-none [&_code]:bg-transparent [&_code]:p-0 [&_code]:font-[inherit] [&_code]:text-[inherit]',
  thematicBreak: 'my-7 border-border',
  blockquote: 'vestry-text-secondary my-5 border-l border-border-strong pl-4',
  list: 'vestry-type-normal vestry-text-primary my-4 space-y-2 pl-5',
  listItem: 'pl-1 marker:text-zinc-400',
  tableViewport: 'my-6 overflow-x-auto',
  table: 'w-full min-w-[36rem] border-collapse text-left',
  tableHeadRow: 'border-b border-zinc-300',
  tableHeadCell:
    'vestry-type-xs vestry-text-muted px-3 py-2.5 uppercase tracking-[0.06em] first:pl-0',
  tableBodyRow: 'border-b border-zinc-200 last:border-0',
  tableBodyCell: 'vestry-type-normal vestry-text-secondary px-3 py-3 align-top first:pl-0',
} as const
