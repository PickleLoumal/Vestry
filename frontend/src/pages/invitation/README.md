# Private beta invitation

Standalone React letter at `/invitation.html`, addressed to Xiaohaiyang Kiona and dated September 13, 2026. The approved English copy invites the recipient to Vestry’s private beta.

The centered Download Vestry action follows the second paragraph. It reuses the product’s dark `button-surface.css` style and Lucide `ArrowRight`, and opens https://github.com/PickleLoumal/Vestry-Releases/releases in a new tab.

From `frontend/`:

```sh
npx vite --config vite.invitation.config.ts
```

Preview: http://127.0.0.1:5181/invitation.html. When a build is authorized, `npx vite build --config vite.invitation.config.ts` emits `dist-invitation/`. The standalone entry has no product providers or API proxy. `noindex, nofollow` requests search exclusion; it is not access control.

## Presentation and assets

- Letterhead: selectable Baskerville serif small caps in navy and blue-grey, followed by the date and invitation descriptor.
- Paper: `assets/cotton-paper-v1.png`, blended at 14% over #f4f1e9. Its prompt is preserved alongside it.
- Recipient: transparent `assets/xiaohaiyang-kiona-fine-script-v1.png`, with a small SVG dilation to strengthen its strokes.
- Sender: transparent `assets/jiang-signature-mist-blue-v1.png`, overlapping JIANG JIAJUN above Founder, CEO, following Very sincerely yours.
- Both handwriting images retain generation provenance in their adjacent prompt files. Source paths are historical references, not runtime dependencies.
- Body, date and signoff: locally bundled Special Elite Regular. Font source: https://github.com/google/fonts/tree/main/apache/specialelite ; Apache 2.0 license in `assets/fonts/SpecialElite-LICENSE.txt`.
- First Vestry mention: green hand-drawn quotation marks and underline, rendered as decorative inline SVG.

Earlier image and font experiments are not loaded by this page and are excluded from the production asset commit. No invitation acceptance, account provisioning or privacy agreement flow is connected.

The current Git closeout checks source dependencies, image alpha, formatting and whitespace. It does not rerun a release build or browser visual acceptance.
