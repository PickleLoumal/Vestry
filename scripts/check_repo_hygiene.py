from __future__ import annotations

import sys
from pathlib import Path


FORBIDDEN_DIRS = (
    ".claude_code_leaked",
    "claude_code_leaked",
    "backups",
    "data-snapshots",
    "data/tool_results",
)

FORBIDDEN_FILE_PATTERNS = (
    ".env.bak*",
    ".env.backup*",
    "*.env.bak*",
    "*.env.backup*",
    "config/*.bak*",
    "config/*.backup*",
    "config/.env*.bak*",
    "config/.env*.backup*",
    "frontend/*.bak*",
    "frontend/*.backup*",
    "frontend/.env*.bak*",
    "frontend/.env*.backup*",
)


def find_hygiene_violations(root: Path) -> list[str]:
    repo_root = root.resolve()
    violations: set[str] = set()

    for relative_dir in FORBIDDEN_DIRS:
        if (repo_root / relative_dir).exists():
            violations.add(f"{relative_dir.rstrip('/')}/")

    for pattern in FORBIDDEN_FILE_PATTERNS:
        for path in repo_root.glob(pattern):
            if path.is_file():
                violations.add(path.relative_to(repo_root).as_posix())

    return sorted(violations)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    root = Path(args[0]) if args else Path.cwd()
    violations = find_hygiene_violations(root)
    if violations:
        print("Repo hygiene check failed. Move these local artifacts out of the repo:")
        for path in violations:
            print(f"  - {path}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
