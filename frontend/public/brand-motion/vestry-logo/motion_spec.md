# Vestry Logo Motion Spec

## Source

- Source asset: `frontend/src/assets/icons/vestry-logo.svg`
- Delivery asset: `logo.svg`
- Geometry decision: preserve the exact five-path Vestry mark. No raster trace, no redrawn glyph, no generated approximation.
- Motion page: `logo_motion.html`
- Motion stylesheet: `motion.css`

## Redesign Rationale

The first Pixel2Motion showcase was technically functional but visually wrong for Vestry: it looked like a generic animation demo with principle chips and atomic examples. This version removes the tool-shell presentation and turns the deliverable into a branded motion intro.

## Personality

- Words: precise, institutional, architectural.
- Axis: low-energy / serious.
- Feel: folded private ledger, not elastic logo toy.
- Duration: `1900ms`
- Motion rules:
  - no bounce
  - no squash/stretch
  - no path morphing
  - final frame must equal the static SVG geometry

## Choreography

Pattern: folded ledger reveal.

| Phase | Time | Motion |
|---|---:|---|
| Staging | 0-180ms | mark begins from a low, quiet presence |
| Top cut | 180-680ms | top slab slides into perspective first, establishing the folded-cube plane |
| Inner lock | 340-980ms | inner fold drops into the center line |
| Wall close | 460-1280ms | left and right walls close inward with small perspective rotation |
| Ridge lock | 680-1480ms | right internal ridge settles last |
| Brand reveal | 1100-1900ms | wordmark, descriptor, and controls fade up after the mark is stable |

## Implementation Notes

- `motion.css` targets semantic ids: `#top-fold`, `#inner-fold`, `#left-wall`, `#right-wall`, `#right-fold`.
- `logo_motion.html` keeps review controls but hides the generic Pixel2Motion showcase chrome.
- QA hooks preserved:
  - `#logo-root`
  - `data-p2m-duration="1900"`
  - `window.__p2mReady`
  - `?static=1`
  - `?t=<milliseconds>`
- Scrubbing uses the Web Animations API to pause animations at deterministic frame times.

## QA Status

- Non-browser checks completed:
  - SVG/HTML source validation.
  - `git diff --check`.
- Browser/Playwright motion QA not run because Vestry workflow requires explicit Browser/Chrome/Computer Use authorization for the current turn.
