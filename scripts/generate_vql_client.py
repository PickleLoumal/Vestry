"""Generate static Python request types from the native VQL contracts.

Run in the development environment. Generated TypedDicts execute as ordinary
dicts; the host's canonical parser remains the only request validator.
"""

import ast
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from vestry.vql.contracts import Program

ROOT = Path(__file__).resolve().parents[1]


def generate(output=ROOT / "vestry/vql/sdk/ledger_client"):
    with TemporaryDirectory() as directory:
        source = Path(directory) / "Program.json"
        source.write_text(json.dumps(Program.model_json_schema()))
        subprocess.run(
            [
                sys.executable,
                "-m",
                "datamodel_code_generator",
                "--input",
                str(source),
                "--input-file-type",
                "jsonschema",
                "--output-model-type",
                "typing.TypedDict",
                "--target-python-version",
                "3.13",
                "--no-use-closed-typed-dict",
                "--disable-future-imports",
                "--formatters",
                "ruff-check",
                "ruff-format",
                "--use-union-operator",
                "--use-standard-collections",
                "--import-overrides",
                json.dumps({"SourceReference": ".references"}),
                "--use-field-description",
                "--use-schema-description",
                "--disable-timestamp",
                "--output",
                str(output / "program.py"),
            ],
            check=True,
        )
        module = output / "program.py"
        source = module.read_text()
        names = [
            node.name if isinstance(node, ast.ClassDef) else node.name.id
            for node in ast.parse(source).body
            if isinstance(node, (ast.ClassDef, ast.TypeAlias))
        ]
        exports = "".join(f'    "{name}",\n' for name in sorted(names))
        module.write_text(f"{source.rstrip()}\n\n\n__all__ = [\n{exports}]\n")


if __name__ == "__main__":
    generate()
