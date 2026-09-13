# Leviathanvestry — Make room for what matters

56-second English brand launch film. 1920 × 1080, 30 fps, H.264, stereo AAC.
Minimal black / silver art direction based on the supplied brand reference, with a warm ivory product chapter. No fundraising language, currency amounts, invented traction, or voiceover.

## Watch and edit

- Final film: `out/Leviathanvestry-Launch-1080p.mp4`
- Preview page: `preview.html`
- Composition and copy: `src/LaunchFilm.tsx`
- Original score: `public/soundtrack.wav`
- Reference supplied by the owner: `public/brand-reference.jpg`

This folder is an independent Remotion project. The existing parent project's installed dependencies also support running it in this checkout.

```sh
# For a fresh standalone copy:
npm ci

npm start        # Remotion Studio, port 3100
npm run check   # TypeScript
npm run stills  # Nine full-resolution storyboard frames
npm run render  # Full MP4
```

The renderer uses installed Chrome on macOS. Set `CHROME_PATH` for another browser installation; otherwise Remotion resolves its browser. All motion is driven by the composition frame. Fonts and audio are local, so a render does not need a font or media service.

## Edit structure

| Time | Chapter | Main copy |
| --- | --- | --- |
| 00–06 | Life | Life moves. |
| 06–12 | Clarity | Your money. One clear picture. |
| 12–20 | Brand reveal | Financial intelligence. For the life you want. |
| 20–26 | Overview | Everything. In perspective. |
| 26–36 | Decision | Can I take a month off? |
| 36–43 | Trust | Grounded. Considered. Yours. |
| 43–49 | Possibility | Less noise. More possibility. |
| 49–56 | Brand close | Make room for what matters. |

Product visuals are editorial illustrations of accounts, commitments, goals, and scenario exploration. They are not screen recordings or a claim that the illustrated layout ships in the application. The rising line contains no real financial data or projected return. This is stated in the product chapter itself.

## Asset provenance

- Brand SVG: copied from the owner's local brand component library, `src/library/assets/leviathanvestry-wordmark.svg`; built from Libre Caslon Text outlines. A separate `1` retains the supplied year-one mark.
- Brand material: animated gradients, perspective, and deterministic SVG grain authored in Remotion. The supplied JPG is retained for reference; it is not stretched into the video.
- Typography: Inter Variable and Libre Caslon Text, with SIL Open Font License files under `public/fonts/`.
- Music: original synthesized pads, bell/piano-like notes, stereo echoes, and soft low-register accents. No third-party music samples. Regenerate with NumPy using `scripts/soundtrack.py`; the 48 kHz stereo WAV is included, so Python is not required to render.

Rendering API reference: [Remotion rendering documentation](https://www.remotion.dev/docs/render).
