# Private beta invitation

Standalone React letter at `/invitation.html`, dated September 13, 2026. The English copy invites the recipient to Vestry’s private beta. The preview controls switch between Xiaohaiyang Kiona, Guoyixuan Francis, Chenyanxi Emily, Huangjiangjiang Mike, Liukexin Lydia, Wang Yiheng, Yinboyan Cedar and Baiyixuan Amber.

The next-page control turns a translucent sheet over the letter. Once it settles, Download Vestry appears at the sheet’s center. It reuses the product’s dark `button-surface.css` style and Lucide `ArrowRight`, and opens https://github.com/PickleLoumal/Vestry-Releases/releases in a new tab. Turning back hides the action and removes it from keyboard navigation.

From `frontend/`:

```sh
npx vite --config vite.invitation.config.ts
```

Preview: http://127.0.0.1:5181/invitation.html. When a build is authorized, `npx vite build --config vite.invitation.config.ts` emits `dist-invitation/`. The standalone entry has no product providers or API proxy. `noindex, nofollow` requests search exclusion; it is not access control.

## Presentation and assets

- Letterhead: selectable Baskerville serif small caps in navy and blue-grey, followed by the date and invitation descriptor. SVG lighting derives its edge relief from the same glyph alpha as the visible text; no separate text canvas is overlaid.
- Paper: `assets/cotton-paper-v1.png`, blended at 14% over #f4f1e9. Its prompt is preserved alongside it.
- Recipient: eight transparent `assets/*-fine-script-v1.png` images with the same small SVG dilation to strengthen their strokes. Their original aspect ratios are preserved.
- Sender: transparent `assets/jiang-signature-mist-blue-v1.png`, overlapping JIANG JIAJUN above Founder, CEO, following Very sincerely yours.
- The handwriting images retain generation provenance in their adjacent prompt files. Source paths are historical references, not runtime dependencies.
- Body, date and signoff: locally bundled Special Elite Regular. Font source: https://github.com/google/fonts/tree/main/apache/specialelite ; Apache 2.0 license in `assets/fonts/SpecialElite-LICENSE.txt`.
- First Vestry mention: three transparent decorative PNG assets (`highlighter-quote-left-v1`, `highlighter-quote-right-v1`, `highlighter-underline-v1`).
- Translucent sheet: `VellumPage.tsx` uses a subdivided Three.js mesh, a captured letter texture from `html-to-image`, preblurred transmission and a moving shadow. Resize and recipient changes refresh the texture; reduced-motion preferences skip the turn animation. Print hides the sheet and preview controls.

The current preview requires working WebGL and successful letter capture for page turning. Initialization/capture failure disables the turn control; because the download action lives on the covered sheet, it is also unavailable in that case. A fallback download path is not implemented.

Earlier image and font experiments are not loaded by this page and are excluded from the production asset commit. No invitation acceptance, account provisioning or privacy agreement flow is connected.

The current Git closeout checks source dependencies, targeted TypeScript validation and whitespace. It does not run a release build or establish final browser visual acceptance.
