# Plugins icon

Approved four-module plugin artwork, vector-redrawn on a 24×24 grid. Three
aligned blue-gray rounded frames surround a sand-gold frame rotated 20 degrees.
The 2.15 stroke matches the existing Edition62 weight; aligned frames have a
0.70-unit clear gap. Every SVG has a transparent background and no raster data.

`svg/<mode>/<appearance>/ui_plugins.svg` contains the ten independent exports.
Automatic resolves to hierarchical. The dark multicolor source uses the final
runtime dark palette so the standalone export and inline component match.
Monochrome source files preserve the neutral library gradient; `VestryIcon`
inherits `currentColor` in monochrome/interface usage.

Edit the geometry in `frontend/scripts/generate-vestry-plugin-icon.py`, then run
that script and `frontend/scripts/generate-vestry-inline-icons.py` from the
repository root. The first script updates the sources and SHA256 manifest; the
second registers all variants for the existing renderer.

Preview in Storybook under `Icons/Plugins`. This addition does not replace
any existing navigation icon or alter saved appearance settings.
