---
name: pdf
display_name: PDF
domain: general
version: "26.1104.22356.1"
priority: 90
description: "OpenAI PDF plugin: read, create, inspect, render and verify PDFs, including forms, tables and scanned documents."
when_to_use: "Load for uploaded PDF reading, summaries, tables, charts, scanned documents, PDF creation/editing or form filling."
allowed_tools:
  - view_image
  - analysis_exec
  - analysis_write
---

# PDF plugin — Vestry host binding

Use the supplied OpenAI PDF plugin directly: **before PDF work, load
`Skill(skill="pdf", resource="upstream.md")` and follow its complete workflow**.
That companion is the unchanged plugin skill, including visual verification and
AcroForm validation. [SOURCE.md](SOURCE.md) records its version and digest.

## Host bindings

- Execute the upstream Python and Poppler workflows through `analysis_exec`;
  use `analysis_write` to resume running commands. Attachments are available
  under `$VESTRY_DATA_DIR`; working files under `$VESTRY_WORKSPACE_DIR`.
- Inspect rendered PNGs with `view_image(path=...)`. Uploaded or published
  images can also be selected by `source_id`.
- Desktop exception: for CJK PDFs, render using the already bundled PDFium
  CLI: create `$OUTPUT_DIR`, then run
  `python -m pypdfium2_cli render "$INPUT_PDF" --output "$OUTPUT_DIR" --format png`.
  The upstream Poppler package retains a build-machine CMap path after relocation;
  PDFium's built-in CMaps handle these pages independently of text extraction.
  This is the explicitly authorized deviation from the upstream rendering choice.
- Publish deliverables under `$VESTRY_OUTPUTS_DIR` using the analysis artifact
  contract. This binds the upstream `output/pdf/` convention and authoring
  notification to Vestry's existing activity and artifact handling.
- Use Vestry evidence and artifact references in answers, with PDF page numbers
  in source descriptions. These bind the upstream Codex citation directives
  to this host's citation format.
