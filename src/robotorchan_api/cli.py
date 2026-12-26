"""Command-line entry point for the local HTTP service."""

import argparse

import uvicorn

from .app import create_app


def main() -> None:
    """Serve on IPv4 loopback only."""
    parser = argparse.ArgumentParser(prog="robotorchan-api")
    commands = parser.add_subparsers(required=True)
    serve = commands.add_parser("serve", help="Start the local API")
    serve.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be in 1..65535")
    uvicorn.run(create_app(), host=args.host, port=args.port, proxy_headers=False)
