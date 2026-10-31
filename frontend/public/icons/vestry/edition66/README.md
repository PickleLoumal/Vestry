# Edition66 selected icon updates

Source: `/Users/homemini/Downloads/Vestry-Edition66/`.

Only `subscriptions` and `fin_installment_steps` are imported: five modes,
light and dark variants. Original SVG geometry is preserved. These variants
replace the existing IDs during inline-data generation; other icons stay on
their existing sources. Runtime theme colors and interface stroke weights
continue to be applied by `VestryIcon`.

Regenerate inline data with `python3 frontend/scripts/generate-vestry-inline-icons.py`.
No runtime or visual validation was performed for this update.
