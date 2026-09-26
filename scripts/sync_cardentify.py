"""Import an authorized Cardentify snapshot and package its artwork for offline use.

Run with the repository venv. Only run when authorized by the resource owner;
Cardentify's public catalogue does not grant a redistribution license.
"""

import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://cards.no2.ac/api/cards"
ASSET_HOST = "r2-cardentify.cdn.no2.ac"


def download(url: str, target: Path) -> bytes:
    subprocess.run(
        [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--retry",
            "2",
            "--max-time",
            "90",
            url,
            "--output",
            str(target),
        ],
        check=True,
    )
    return target.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized", action="store_true", required=True)
    parser.add_argument(
        "--snapshot", type=Path, help="Previously fetched /api/cards JSON"
    )
    args = parser.parse_args()
    destination = ROOT / "frontend/public/card-art/cardentify"
    catalogue_path = ROOT / "frontend/src/components/accounts/card-art/catalogue.json"
    with TemporaryDirectory(prefix="vestry-cardentify-") as tmp:
        staging = Path(tmp)
        records = json.loads(
            args.snapshot.read_bytes()
            if args.snapshot
            else download(SOURCE, staging / "source.json")
        )
        urls = sorted({image["image"] for card in records for image in card["images"]})

        def prepare(url: str) -> tuple[str, dict]:
            parsed = urlparse(url)
            if parsed.scheme != "https" or parsed.netloc != ASSET_HOST:
                raise ValueError(f"Unexpected artwork origin: {url}")
            original = staging / Path(parsed.path).name
            raw = download(url, original)
            digest = sha256(raw).hexdigest()
            if original.suffix == ".svg":
                name = f"{digest}.svg"
                (staging / name).write_bytes(raw)
            else:
                name = f"{digest}.webp"
                with Image.open(BytesIO(raw)) as image:
                    image = ImageOps.exif_transpose(image).convert("RGBA")
                    image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
                    image.save(staging / name, "WEBP", quality=92, method=6)
            return url, {"file": name, "originalSha256": digest}

        assets = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            for index, (url, asset) in enumerate(pool.map(prepare, urls), 1):
                assets[url] = asset
                if index % 50 == 0 or index == len(urls):
                    print(f"Prepared {index}/{len(urls)} artwork files", flush=True)
        entries = []
        for card in records:
            for image in card["images"]:
                entries.append(
                    {
                        "id": f"cardentify:{card['id']}:{image['asset_id']}",
                        "name": card["name"],
                        "issuer": card["issuer"]["name"],
                        "issuerEnglish": card["issuer"].get("english_name") or "",
                        "country": card["card"].get("country")
                        or card["issuer"].get("country")
                        or "",
                        "network": card["card"].get("brand") or "",
                        "source": image.get("source") or "",
                        "lowQuality": image.get("low_quality", False),
                        "discontinued": card["card"].get("discontinued", False),
                        "file": assets[image["image"]]["file"],
                        "sourceUrl": image["image"],
                    }
                )
        if not entries or len({entry["id"] for entry in entries}) != len(entries):
            raise ValueError("Empty catalogue or duplicate stable artwork IDs")
        # Publish only after the entire snapshot succeeds. Do not delete files
        # from older snapshots as part of an import.
        destination.mkdir(parents=True, exist_ok=True)
        catalogue_path.parent.mkdir(parents=True, exist_ok=True)
        for asset in assets.values():
            (destination / asset["file"]).write_bytes(
                (staging / asset["file"]).read_bytes()
            )
        snapshot = {
            "source": SOURCE,
            "importedAt": datetime.now(UTC).isoformat(),
            "cardCount": len(records),
            "variantCount": len(entries),
            "assets": assets,
            "records": records,
        }
        (destination / "provenance.json").write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
        )
        catalogue_path.write_text(
            json.dumps(entries, ensure_ascii=False, indent=2) + "\n"
        )
        print(
            f"Imported {len(records)} cards, {len(entries)} variants, "
            f"{len(assets)} files",
            flush=True,
        )


if __name__ == "__main__":
    main()
