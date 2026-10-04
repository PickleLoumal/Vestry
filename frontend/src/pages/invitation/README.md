# Private beta invitation

Standalone React letter at `/invitation.html`, dated September 13, 2026. The English copy invites the recipient to Vestry’s private beta. No recipient controls are shown. The default recipient is Xiaohaiyang Kiona; the optional `recipient` URL parameter accepts the full name of Xiaohaiyang Kiona, Huangjiangjiang Mike, Wang Yiheng, Yinboyan Cedar or Baiyixuan Amber.

The invitation displays three consecutive sheets: the invitation, the beta calendar and programme letter, then the conversation schedule. `BetaPlan.tsx` contains the latter two sheets; there is no separate beta-plan HTML entry. There is no next-page button. The translucent sheet and its download overlay are not mounted.

The final sheet's highlighted “here” links directly to the Apple Silicon DMG. On page load, the public GitHub Releases API selects the most recently published release with an arm64 DMG, including beta prereleases. If the API is unavailable, the verified v0.2.95 download remains usable (checked 4 October 2026); this fallback does not guarantee the latest version while the API is unavailable.

From `frontend/`:

```sh
npx vite --config vite.invitation.config.ts
```

Preview: http://127.0.0.1:5181/invitation.html. When a build is authorized, `npx vite build --config vite.invitation.config.ts` emits `dist-invitation/`. The standalone entry has no product providers or API proxy. `noindex, nofollow` requests search exclusion; it is not access control.

## Presentation and assets

- Letterhead: selectable Baskerville serif small caps in navy and blue-grey, followed by the date and invitation descriptor. SVG lighting derives its edge relief from the same glyph alpha as the visible text; no separate text canvas is overlaid.
- Paper: `assets/cotton-paper-v1.png`, blended at 14% over #f4f1e9. Its prompt is preserved alongside it.
- Recipient: five transparent `assets/*-fine-script-v1.png` images with the same small SVG dilation to strengthen their strokes. Their original aspect ratios are preserved.
- Joint sign-off: transparent mist-blue signatures above JIANG JIAJUN / Founder, CEO and GUOYI XUAN / Co-founder, stacked with Guoyi Xuan below Jiang Jiajun following Very sincerely yours. Assets: `assets/jiang-signature-mist-blue-v1.png` and `assets/guoyi-xuan-signature-mist-blue-v1.png`.
- The handwriting images retain generation provenance in their adjacent prompt files. Source paths are historical references, not runtime dependencies.
- Body, date and signoff: locally bundled Special Elite Regular. Font source: https://github.com/google/fonts/tree/main/apache/specialelite ; Apache 2.0 license in `assets/fonts/SpecialElite-LICENSE.txt`.
- First Vestry mention: three transparent decorative PNG assets (`highlighter-quote-left-v1`, `highlighter-quote-right-v1`, `highlighter-underline-v1`).


Earlier image and font experiments are not loaded by this page and are excluded from the production asset commit. No invitation acceptance, account provisioning or privacy agreement flow is connected.

The current Git closeout checks source dependencies, targeted TypeScript validation and whitespace. It does not run a release build or establish final browser visual acceptance.
