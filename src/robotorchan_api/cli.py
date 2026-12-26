"""Command-line entry point for the local HTTP service."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .app import create_app
from .settings import Settings


def main() -> None:
    """Serve on IPv4 loopback only."""
    parser = argparse.ArgumentParser(prog="robotorchan-api")
    commands = parser.add_subparsers(required=True)
    serve = commands.add_parser("serve", help="Start the local API")
    serve.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--data-dir", type=Path, default=Path("workspace"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be in 1..65535")
    settings = Settings(data_dir=args.data_dir.resolve())
    with TemporaryDirectory(prefix="robotorchan-") as directory:
        token_file = Path(directory) / "token"
        token_file.write_text(settings.token.get_secret_value(), encoding="ascii")
        print(f"Local bearer token file: {token_file}", flush=True)
        uvicorn.run(
            create_app(settings),
            host=args.host,
            port=args.port,
            proxy_headers=False,
            access_log=False,
        )
