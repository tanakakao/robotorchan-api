"""Compare the complete public schema. Write only on explicit request."""

import argparse
import difflib
import json
from pathlib import Path

from robotorchan_api import create_app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "docs/openapi.json"
    actual = (
        json.dumps(
            create_app().openapi(), sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
        )
        + "\n"
    )
    if args.write:
        path.write_text(actual, encoding="utf-8", newline="\n")
    else:
        expected = path.read_text(encoding="utf-8")
        if expected != actual:
            print(
                "".join(
                    difflib.unified_diff(
                        expected.splitlines(True),
                        actual.splitlines(True),
                        fromfile=str(path),
                        tofile="current",
                    )
                )
            )
            raise SystemExit(1)


if __name__ == "__main__":
    main()
