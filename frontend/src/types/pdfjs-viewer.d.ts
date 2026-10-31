// PDF.js publishes viewer declarations separately from its .mjs entry point.
declare module 'pdfjs-dist/web/pdf_viewer.mjs' {
  export * from 'pdfjs-dist/types/web/pdf_viewer.component'
}
