"""Export the approved four-module plugin artwork in the Vestry icon modes."""

import hashlib
import json
from pathlib import Path

MODES = ("automatic", "monochrome", "hierarchical", "palette", "multicolor")
THEMES = ("light", "dark")
COLORS = {
    "neutral": {
        "light": (("#a8a59e", "#838079"), ("#a8a59e", "#838079")),
        "dark": (("#aba8a2", "#87837c"), ("#aba8a2", "#87837c")),
    },
    "palette": {
        "light": (("#747370", "#4b4a47"), ("#a19e99", "#7b7972")),
        "dark": (("#747370", "#4b4a47"), ("#a19e99", "#7b7972")),
    },
    "multicolor": {
        "light": (("#77909d", "#4e6a77"), ("#b29a7e", "#8e7456")),
        # Use the final runtime dark palette so standalone exports match React.
        "dark": (("#c0d2dc", "#9caebc"), ("#decbb5", "#c0a88f")),
    },
}
MODULES = (
    ("module-top-left", "3.05", "4.05", "primary", ""),
    ("module-bottom-left", "3.05", "14.1", "primary", ""),
    ("module-bottom-right", "13.1", "14.1", "primary", ""),
    (
        "module-plugin",
        "13.35",
        "3.25",
        "secondary",
        ' transform="rotate(20 16.95 6.85)"',
    ),
)


def svg(mode: str, theme: str) -> str:
    resolved = "hierarchical" if mode == "automatic" else mode
    family = resolved if resolved in ("palette", "multicolor") else "neutral"
    primary, secondary = COLORS[family][theme]
    opacity = "0.78" if resolved == "hierarchical" else "1"
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        'viewBox="0 0 24 24" fill="none" data-glyph="ui_plugins" '
        'data-category-id="interface.plugins" data-weight="600" '
        'data-optical-size="24" data-relative-scale="medium" '
        f'data-requested-mode="{mode}" data-resolved-mode="{resolved}" '
        f'data-mode="{resolved}" data-theme="{theme}" '
        'data-style="outline" data-weight-behavior="continuous-stroke-weight">',
        "<defs>",
    ]
    for role, colors in (("primary", primary), ("secondary", secondary)):
        out.append(
            f'<linearGradient id="grad-ui_plugins-{role}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{colors[0]}"/>'
            f'<stop offset="1" stop-color="{colors[1]}"/></linearGradient>'
        )
    out.append("</defs>")
    for name, x, y, role, transform in MODULES:
        alpha = opacity if role == "secondary" else "1"
        out.append(
            f'<rect id="{name}" data-role="{role}" x="{x}" y="{y}" '
            f'width="7.2" height="7.2" rx="1.75"{transform} opacity="{alpha}" '
            f'fill="none" stroke="url(#grad-ui_plugins-{role})" stroke-width="2.15" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
        )
    out.append("</svg>")
    return "".join(out) + "\n"


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "public/icons/vestry/plugins"
    files = []
    for mode in MODES:
        for theme in THEMES:
            path = root / "svg" / mode / theme / "ui_plugins.svg"
            path.parent.mkdir(parents=True, exist_ok=True)
            content = svg(mode, theme).encode("utf-8")
            path.write_bytes(content)
            files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "id": "ui_plugins",
                    "parentId": None,
                    "colorVariant": "outline",
                    "label": "Plugins",
                    "displayGroup": "interface",
                    "historical": False,
                    "mode": mode,
                    "theme": theme,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
            )
    manifest = {
        "source": "User-approved four-module plugin icon, November 8, 2026",
        "importScope": (
            "Vector redraw; three aligned blue-gray modules "
            "and one tilted sand-gold module"
        ),
        "viewBox": "0 0 24 24",
        "files": files,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Exported {len(files)} plugin variants to {root}")


if __name__ == "__main__":
    main()
