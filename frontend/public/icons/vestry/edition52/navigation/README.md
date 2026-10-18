# Navigation optical corrections

The light/dark pencil SVGs are derived from the corresponding original
svg/multicolor/{theme}/pencil.svg assets. Only stroke-width values (including
the cap occlusion mask) change from 2.15 to 1.72.

Navigation renders pencil at 1.5x and other symbols at 1.2x. The correction
1.72 = 2.15 * 1.2 / 1.5 preserves the pencil silhouette scale while matching
adjacent symbols' effective stroke weight. Original library assets are unchanged.
