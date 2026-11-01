# Letterhead ink impression — initial brief

Superseded by `assets/letterhead-ink-color-v2.prompt.md`, which records the current image and actual submitted prompt.

## Reference roles

1. Brand color reference: `../../../../output/imagegen/vestry-invitation-jiang-jiajun-serif-v3.png`.
   Use only the bottom wordmark's color division: deep navy `Leviathan`, muted blue-grey
   `vestry`, and a lighter grey superscript `1`. Do not copy the old letter text or layout.
2. Typography and ink reference: the user-supplied Christian Dior letterhead crop
   `CleanShot 2026-09-13 at 21.38.54@2x.png`.
   Use its historical serif printing and subtle ink edges, not its wording or black-only palette.

## Prompt

Create a letterhead wordmark reading exactly “Leviathanvestry¹”, once, on a single line.
Use reference 1 for the wordmark's color division: “Leviathan” in deep navy, “vestry” in
muted blue-grey, and the raised “1” in light grey. Keep the name uninterrupted, with no
spaces. Use reference 2 for serif typography and letterpress ink texture only. Preserve
fine serifs, subtle ink spread, and gently irregular printed edges. Center the complete
wordmark with clear padding. Fully transparent background, clean alpha edges, no paper,
scenery, checkerboard, or additional text.

## Output requirements

The OpenAI GPT Image 2.5 guide specifies `background: "transparent"` and PNG or WebP
as output parameters, separately from the prompt. The currently exposed built-in
imagegen interface does not expose those parameters or the selected model ID.
The current v2 file has been verified as RGBA with transparent pixels and installed in the page.

Sources consulted on 2026-09-13:
- https://developers.openai.com/api/docs/guides/image-prompting
- https://developers.openai.com/api/docs/guides/image-generation

The earlier CSS preview used approximate color samples from the raster reference: `#002048`,
`#708090`, `#c0b8b8`. These were sampled previews, not asserted canonical brand hex values.
