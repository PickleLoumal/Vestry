#!/usr/bin/env python3
"""List fail-closed gates from a Vestry Python migration without importing it."""

from __future__ import annotations

import argparse
import ast
import json
import re
import tokenize
from pathlib import Path

PREFIXES = (
    "canonical transaction migration refused:",
    "canonical transaction migration rolled back:",
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Extract canonical transaction migration refusal and rollback "
            "messages from source. The script is read-only and does not "
            "connect to PostgreSQL."
        )
    )
    parser.add_argument("migration", type=Path)
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def extract(path: Path) -> list[dict[str, object]]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"migration source does not exist: {resolved}")

    gates: list[dict[str, object]] = []
    seen: set[tuple[int, str]] = set()
    with tokenize.open(resolved) as source:
        tokens = tokenize.generate_tokens(source.readline)
        for token in tokens:
            if token.type != tokenize.STRING:
                continue
            try:
                match = re.match(r"(?i)^([rubf]*)(['\"])", token.string)
                if match is None:
                    continue
                prefix = match.group(1)
                safe_prefix = "".join(
                    character for character in prefix if character.lower() != "f"
                )
                literal = safe_prefix + token.string[len(prefix) :]
                value = ast.literal_eval(literal)
            except (SyntaxError, ValueError):
                continue
            if not isinstance(value, str):
                continue
            for prefix in PREFIXES:
                pattern = re.compile(re.escape(prefix) + r"[^'\r\n]*")
                for occurrence in pattern.finditer(value):
                    message = occurrence.group(0).strip()
                    line = token.start[0] + value.count("\n", 0, occurrence.start())
                    key = (line, message)
                    if key in seen:
                        continue
                    seen.add(key)
                    gates.append(
                        {
                            "line": line,
                            "phase": (
                                "preflight"
                                if " refused:" in message
                                else "verification"
                            ),
                            "message": message,
                        }
                    )
    return gates


def main() -> int:
    args = _parser().parse_args()
    gates = extract(args.migration)
    if not gates:
        raise SystemExit(
            "no canonical transaction refusal/rollback gates found; "
            "confirm the matching migration file"
        )
    if args.as_json:
        print(json.dumps(gates, ensure_ascii=False, indent=2))
    else:
        for gate in gates:
            print(f"{gate['line']}\t{gate['phase']}\t{gate['message']}")
        print(f"TOTAL\t{len(gates)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
