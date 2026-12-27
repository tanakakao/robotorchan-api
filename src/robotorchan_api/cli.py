"""Command-line entry point for the local HTTP service."""

import argparse
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .app import create_app
from .datasets import ResourceError
from .maintenance import backup
from .settings import Settings


def main() -> None:
    """Serve on IPv4 loopback only."""
    parser = argparse.ArgumentParser(prog="robotorchan-api")
    commands = parser.add_subparsers(required=True, dest="command")
    copy = commands.add_parser("backup", help="Copy a stopped workspace to a new directory")
    copy.add_argument("--data-dir", type=Path, required=True)
    copy.add_argument("--destination", type=Path, required=True)
    serve = commands.add_parser("serve", help="Start the local API")
    serve.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--data-dir", type=Path, default=Path("workspace"))
    serve.add_argument("--max-jobs", type=int, default=4)
    serve.add_argument("--job-timeout-seconds", type=int, default=1800)
    serve.add_argument("--max-body-bytes", type=int, default=1048576)
    args = parser.parse_args()
    if args.command == "backup":
        try:
            backup(args.data_dir, args.destination)
        except (ValueError, OSError, sqlite3.Error, ResourceError) as exc:
            parser.error(
                str(exc)
                if isinstance(exc, ValueError)
                else "Backup unavailable. Check workspace, lock and destination."
            )
        return
    if not 1 <= args.port <= 65535:
        parser.error("port must be in 1..65535")
    if not 1 <= args.max_jobs <= 64 or not 1 <= args.job_timeout_seconds <= 86400:
        parser.error("max-jobs must be 1..64 and job-timeout-seconds must be 1..86400")
    if not 1 <= args.max_body_bytes <= 16777216:
        parser.error("max-body-bytes must be in 1..16777216")
    settings = Settings(
        max_body_bytes=args.max_body_bytes,
        data_dir=args.data_dir.absolute(),
        max_jobs=args.max_jobs,
        job_timeout_seconds=args.job_timeout_seconds,
    )
    with TemporaryDirectory(prefix="robotorchan-") as directory:
        token_file = Path(directory) / "token"
        token_file.touch(mode=0o600, exist_ok=False)
        token_file.write_text(settings.token.get_secret_value(), encoding="ascii")
        print(f"Local bearer token file: {token_file}", flush=True)
        uvicorn.run(
            create_app(settings),
            host=args.host,
            port=args.port,
            proxy_headers=False,
            access_log=False,
        )
