# Icon editor

Settings → Category icons (`/settings/icons`) edits device-local category defaults and per-symbol overrides. Drafts affect only this page; Save applies them only to category SVGs and their picker/preview. All interface SVGs use monochrome currentColor, ignore saved rendering/color overrides, and do not subscribe to those preferences. A symbol used as a category can be customized without affecting the same symbol used as a button. Classic remains available. The category picker follows rendering preferences; single-color modes use the saved category color, and other modes replace the color control with a settings button linking to Category icons. Original source SVGs remain unchanged.

The pooled SVG compiler retains authored `data-role` attributes. The renderer maps each gradient to its path role, changes stops and rotates the gradient around its authored center (including user-space gradients). It preserves masks, path geometry, stroke widths, opacity and optical translations. Solid paint uses the first color for both stops. Monochrome/hierarchical use the primary color; other modes retain separate role colors. Original theme palettes are used when custom colors are disabled.

## Motion reference, 2026-10-18

REA static analysis of locally captured October 12 Linear bundles:
- `Avatar.CEmWTCnT.js`: icon color delay is column × 5ms + visible row × 20ms.
- `style-jp4TycKJ.css`: icon list animates `fill` with `--speed-highlightFadeOut` = 150ms and that delay; Linear additionally disables these transitions on list hover.
- `AnimatedPopoverContainer.CFZIAKur.js`: opening scale .98 → 1, opacity, spring tension 1500/friction 100; reduced-motion immediate.
- REA parent evidence: `ev_19534683c6e349848275cbf77484ae1ef627ab81ac2c9a8cc767d555ee373938`. Static facts retained; semantic coverage partial, not runtime equivalence.

Vestry adapts the color wave to inline SVG `stop-color`, `stroke`, and `fill`, recalculates row/column offsets from the responsive grid's visible start and caps delay at 180ms. It keeps transitions on hover so the color controls produce a consistent preview. Mode indicator/preview use a high-damping Framer Motion spring. Reduced motion removes color delays and entrance movement. No animated bitmap layers, geometry scaling to fix alignment, or per-icon React updates during picker recoloring.
