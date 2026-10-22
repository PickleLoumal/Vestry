"""Measure painted SVG bounds and alpha centroid without UI screenshots.
Requires rsvg-convert and Pillow (repo venv). Raster samples are measurement-only;
product icons remain inline SVG.
"""
import concurrent.futures
import io
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "public/icons/vestry/edition52/svg"
SCALE = 20
CORRECTIONS = {}

def measure(path):
    root = ET.parse(path).getroot()
    offset = CORRECTIONS.get(path.stem)
    if offset:
        group = ET.Element("{http://www.w3.org/2000/svg}g", {"transform": f"translate({offset[0]} {offset[1]})"})
        for child in list(root):
            root.remove(child)
            group.append(child)
        root.append(group)
    root.set("viewBox", "-4 -4 32 32")
    root.set("width", "640")
    root.set("height", "640")
    png = subprocess.run(["rsvg-convert"], input=ET.tostring(root), capture_output=True, check=True).stdout
    alpha = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3].astype(float) / 255
    y, x = np.nonzero(alpha > 0.02)
    bounds = [x.min()/SCALE-4, y.min()/SCALE-4, (x.max()+1)/SCALE-4, (y.max()+1)/SCALE-4]
    weights = alpha.sum()
    centroid = [((alpha.sum(axis=0)*np.arange(640)).sum()/weights+0.5)/SCALE-4,
                ((alpha.sum(axis=1)*np.arange(640)).sum()/weights+0.5)/SCALE-4]
    return str(path.relative_to(SOURCE)).removesuffix(".svg"), {
        "bounds": [round(float(v), 3) for v in bounds],
        "centerOffset": [round((bounds[i]+bounds[i+2])/2-12, 3) for i in range(2)],
        "alphaCentroidOffset": [round(float(v)-12, 3) for v in centroid],
        "paintedArea": round(float(weights)/SCALE**2, 3),
        "clipped": bool(min(bounds[:2]) < 0 or max(bounds[2:]) > 24)
    }

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", default="/tmp/vestry-icon-geometry.json")
    parser.add_argument("--all-variants", action="store_true")
    parser.add_argument("--corrections", type=Path)
    args = parser.parse_args()
    SOURCE = args.source
    if args.corrections:
        CORRECTIONS = json.loads(args.corrections.read_text())
    paths = sorted(SOURCE.rglob("*.svg") if args.all_variants else (SOURCE/"multicolor/light").glob("*.svg"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        result = dict(executor.map(measure, paths))
    Path(args.output).write_text(json.dumps(result, indent=2)+"\n")
    for key, value in result.items():
        if max(map(abs, value["centerOffset"])) >= .5 or value["clipped"]:
            print(key, value["centerOffset"], value["alphaCentroidOffset"], "CLIPPED" if value["clipped"] else "")
    print(f"Measured {len(result)} variants: {args.output}")
