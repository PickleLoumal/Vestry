/**
 * Keep ordinary currency amounts out of remark-math's `$...$` delimiter syntax.
 * This intentionally leaves escaped dollar signs alone so explicit markdown/LaTeX
 * remains available to callers that need it.
 */
export const normalizeCurrencyMarkdown = (markdown: string): string =>
  markdown
    .replace(/\bUS\$\s*(\d[\d,]*(?:\.\d+)?)(?:\s*USD\b)?/gi, 'USD $1')
    .replace(/(^|[^\\])\$(\d[\d,]*(?:\.\d+)?)\s*USD\b/gim, '$1USD $2')
    .replace(
      /(^|[^\\])\$(\d[\d,]*(?:\.\d+)?)\s*(trillion|billion|million|thousand|T|B|M|K|bn|mn)\b/gim,
      '$1USD $2 $3'
    )
    .replace(/(^|[^\\])\$(\d[\d,]*(?:\.\d+)?)/gm, '$1USD $2')
