"""Run a private, non-writing CSV judgment preview."""

import argparse
import asyncio
import json
import os
from datetime import date
from pathlib import Path

from .engine import run_import


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--categories", type=Path)
    args = parser.parse_args()
    key = os.environ.get("TYPESAFE_API_KEY")
    if not key:
        parser.error("TYPESAFE_API_KEY must be supplied through the environment")
    catalog = json.loads(args.categories.read_text()) if args.categories else None
    asyncio.run(
        run_import(
            args.source,
            args.output,
            key,
            as_of=args.as_of.isoformat(),
            category_catalog=catalog,
        )
    )


if __name__ == "__main__":
    main()
