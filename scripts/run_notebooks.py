"""Run each chapter with a fresh kernel against a disposable CLI workspace."""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import nbformat
from local_server import serve
from nbclient import NotebookClient


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("chapters", nargs="*", type=int, choices=range(1, 9))
    parser.add_argument(
        "--record",
        action="store_true",
        help="Replace sample stdout after running trusted chapters locally",
    )
    args = parser.parse_args()
    folder = Path(__file__).resolve().parents[1] / "notebooks"
    with TemporaryDirectory() as tmp, serve(Path(tmp)) as (c, _, token, _):
        env = os.environ | {
            "ROBOTORCHAN_TOKEN_FILE": str(token),
            "ROBOTORCHAN_PORT": str(c.base_url.port),
        }
        for number in args.chapters or range(1, 9):
            (path,) = folder.glob(f"{number:02}_*.ipynb")
            doc = nbformat.read(path, as_version=4)
            nbformat.validate(doc)
            for cell in doc.cells:
                if cell.cell_type == "code":
                    cell.execution_count = None
                    cell.outputs = []
            print(path.name, flush=True)
            NotebookClient(doc, timeout=300, kernel_name="python3").execute(
                cwd=str(folder), env=env
            )
            assert all(cell.execution_count for cell in doc.cells if cell.cell_type == "code")
            if args.record:
                for cell in doc.cells:
                    cell.metadata.pop("execution", None)
                    if cell.cell_type == "code":
                        if any(
                            out.output_type != "stream" or out.name != "stdout"
                            for out in cell.outputs
                        ):
                            raise ValueError("Unexpected output")
                text = nbformat.writes(doc)
                if token.read_text().strip() in text or str(token) in text:
                    raise ValueError("Refusing to record credentials")
                nbformat.write(doc, path)


if __name__ == "__main__":
    main()
