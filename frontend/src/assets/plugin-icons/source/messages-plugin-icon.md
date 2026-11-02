# Messages plugin icon

Native macOS 27 Messages artwork, adapted on 2026-11-01 to the existing Vestry
`PluginLogo` container. No AI generation, recoloring, redrawing, added frame,
or additional shadow. Shared plugin layout and other plugin assets are unchanged.

## Source

- Application: `/System/Applications/Messages.app`
- Source catalog: `Contents/Resources/Assets.car`
- Catalog SHA-256: `ccd1a1b22aafea21152a692d265c37ac9509fe679a7c45abfec3a1e2110dc9cd`
- `assetutil --info` reports platform `macosx-ios`, platform version `27.0`,
  authoring tool `Xcode 27.0 (27A200c)`.
- Native `Icon Image` rendition: `AppIcon`, 1024 × 1024, `UIAppearanceAny`.
- Rendition name:
  `AppIcon1024x1024_UIAppearanceAny_BB76544A-8994-49DF-9813-212BC0FD6F1D-49367-000003AD3F72FAFD.png`
- Extraction uses the system CoreUI `CUICatalog`, initialized with that exact
  catalog URL, and `iconImageWithName:scaleFactor:displayGamut:layoutDirection:desiredSize:`
  with `AppIcon`, scale `1`, gamut `1`, layout direction `0`, desired size `1024 × 1024`.
  The returned `CUINamedMultisizeImage` contains the 1024 × 1024 native CGImage.

The initially copied `AppIcon.icns` fallback had a maximum raster size of only
256 × 256 and included transparent outer padding and a baked outside shadow.
Its source SHA-256 is
`016775c2d0c7950ba6f7950434502b32e112af2ef6e7b4c583d69afa6f2fb4f0`.
The catalog's higher-resolution native rendition is used for the final asset.

## Deterministic adaptation

The 1024-pixel native rendition's opaque green tile occupies the half-open
rectangle **(100, 100, 924, 924)**. Crop to that 824 × 824 rectangle, removing
only the surrounding padding and outside shadow; resize to **1024 × 1024**
with Pillow `Image.Resampling.LANCZOS` and save as RGBA PNG.

```python
image = Image.open(native_rendition).convert("RGBA")
image.crop((100, 100, 924, 924)).resize(
    (1024, 1024), Image.Resampling.LANCZOS
).save("messages.png", optimize=True)
```

The native green background, glass bubble, highlight and material remain intact.
The green tile now reaches the existing container edges; `PluginLogo` owns the
final corner clipping. This removes the visible white inset plate caused by
showing its glass surface through the source's outer transparent margin.

Output: `../messages.png`.
Output SHA-256: `483d8f0f1f993876c0cd60897dc6ba940325a5a3d6bf49d918616bfe4a698907`.

Visual verification used the user-supplied directory/detail screenshots and a
local before/after asset contact sheet at 16, 40, 60 and 120 pixels. This is asset
verification, not a browser/Electron rendering or interaction acceptance claim.
