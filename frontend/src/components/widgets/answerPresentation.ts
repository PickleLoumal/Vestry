/**
 * Shared visual contract for the live Markdown preview and the canonical
 * AnswerDocument renderer. Keeping these as element-level tokens prevents the
 * preview from changing typography or table geometry when the typed document
 * replaces it.
 */
export const answerPresentation = {
  article: 'min-w-0 max-w-none text-zinc-900 [font-family:var(--font-family-sans)]',
  paragraph: 'mb-4 text-[14px] font-normal leading-7 text-zinc-900 last:mb-0',
  heading1: 'mb-5 mt-10 text-[18px] font-medium tracking-tight text-zinc-950 first:mt-0',
  heading2: 'mb-4 mt-8 text-[15px] font-medium tracking-tight text-zinc-950 first:mt-0',
  heading3: 'mb-3 mt-7 text-[13px] font-semibold tracking-tight text-zinc-950 first:mt-0',
  heading4:
    'mb-2 mt-6 text-[12px] font-semibold uppercase tracking-[0.06em] text-zinc-700 first:mt-0',
  link: 'font-medium text-zinc-900 underline decoration-zinc-300 underline-offset-4 transition-colors hover:decoration-zinc-900',
  inlineCode: 'rounded bg-zinc-100 px-1 py-0.5 font-mono text-[0.88em] text-zinc-800',
  codeBlock:
    'my-5 overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-950 p-4 font-mono text-[12px] leading-5 text-zinc-100 [&_code]:rounded-none [&_code]:bg-transparent [&_code]:p-0 [&_code]:font-[inherit] [&_code]:text-[inherit]',
  thematicBreak: 'my-7 border-zinc-200',
  blockquote: 'my-5 border-l border-zinc-300 pl-4 text-zinc-700',
  list: 'my-4 space-y-2 pl-5 text-[14px] leading-7 text-zinc-900',
  listItem: 'pl-1 marker:text-zinc-400',
  tableViewport: 'my-6 overflow-x-auto',
  table: 'w-full min-w-[36rem] border-collapse text-left',
  tableHeadRow: 'border-b border-zinc-300',
  tableHeadCell:
    'px-3 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500 first:pl-0',
  tableBodyRow: 'border-b border-zinc-200 last:border-0',
  tableBodyCell: 'px-3 py-3 align-top text-[13px] leading-5 text-zinc-800 first:pl-0',
} as const
