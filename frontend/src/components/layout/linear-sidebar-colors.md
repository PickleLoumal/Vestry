# Sidebar color roles

Reference: retained Linear web snapshot `20260809`, `darkThemeRefresh.CtnOzrES.js` (8659 bytes). REA static analysis parent evidence: `ev_14a462a8df5c385bffb01507749d814d4110c0b6764d78938fb5df29b08c5599`. One source parsed without errors; imported color conversion and live computed values were not available. This is historical source evidence, not current Linear runtime verification.

Observed roles: `labelTitle`, `labelBase`, `labelMuted`, `labelFaint`; separate `sidebarLinkBg` and `sidebarLinkBgActive`; `sidebarTheme()` derives its own sub-theme. The generator adjusts lightness and chroma independently rather than globally whitening artwork.

Vestry applies this separation through scoped sidebar tokens, with explicit normal, muted, selected text, hover, selected and selected-hover colors. Values are Vestry design choices, not claimed Linear sampled colors. Existing SVG gradients and user-defined colors are retained. Dimensions, typography and interactions are unchanged.

## Screenshot correction, 2026-10-18

The supplied Linear screenshot supersedes the earlier interpretation for navigation: inactive labels and icons share gray; selected labels and icons share white on neutral dark gray. Vestry dark sidebar now uses #0b0b0b background, #969696 inactive text, #242424 selected background and #ffffff selected text. These are screenshot-guided choices, not live computed-style samples. Navigation icons explicitly inherit row color via the monochrome SVG variant; favorite/account artwork and icons outside navigation retain their own palettes.
