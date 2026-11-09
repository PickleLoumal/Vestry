"""Compile approved icon sources into deduplicated React node data."""
import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
sources = [
    root / f"public/icons/vestry/{edition}"
    for edition in ("edition59", "edition62", "interface-controls", "plugins")
]
override_root = root / "public/icons/vestry/edition66/svg"
source_overrides = {
    str(path.relative_to(override_root)).removesuffix(".svg"): path
    for path in override_root.rglob("*.svg")
}
dark_palette = json.loads((root / "src/components/icons/vestryDarkPalette.json").read_text())

def themed_root(path):
    element = ET.parse(path).getroot()
    if "dark" in path.parts:
        for stop in element.iter("{http://www.w3.org/2000/svg}stop"):
            color = stop.get("stop-color")
            if color in dark_palette:
                stop.set("stop-color", dark_palette[color])
    return element

nodes = []
indices = {}
icons = {}

def camel(key):
    return re.sub(r"-([a-z])", lambda m: m[1].upper(), key)

def compile_node(element):
    tag = element.tag.split("}")[-1]
    assert tag in {"svg", "defs", "g", "path", "rect", "linearGradient", "stop", "mask", "clipPath"}
    props = {}
    for key, value in element.attrib.items():
        if (key.startswith("data-") and key != "data-role") or (tag == "svg" and key in {"width", "height"}):
            continue
        if key == "style":
            value = {camel(k): v for k, v in (pair.split(":", 1) for pair in value.split(";") if pair)}
        props[key if key.startswith("data-") else camel(key)] = value
    node = [tag, props, [compile_node(child) for child in element]]
    serialized = json.dumps(node, separators=(",", ":"))
    if serialized not in indices:
        indices[serialized] = len(nodes)
        nodes.append(node)
    return indices[serialized]

for source in sources:
    for path in sorted((source / "svg").rglob("*.svg")):
        key = str(path.relative_to(source / "svg")).removesuffix(".svg")
        assert key not in icons, f"Duplicate icon variant: {key}"
        icons[key] = compile_node(themed_root(source_overrides.get(key, path)))
for path in sorted((root / "public/icons/vestry/edition52/navigation").rglob("*.svg")):
    icons["navigation/" + str(path.relative_to(root / "public/icons/vestry/edition52/navigation")).removesuffix(".svg")] = compile_node(themed_root(path))
output = root / "src/components/icons/vestryInlineData.json"
output.write_text(json.dumps({"nodes": nodes, "icons": icons}, separators=(",", ":")) + "\n")
print(f"{len(icons)} variants, {len(nodes)} shared nodes, {output.stat().st_size} bytes")
