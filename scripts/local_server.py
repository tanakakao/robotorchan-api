"""Start a temporary loopback CLI for release checks."""

import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

import httpx


@contextmanager
def serve(root: Path) -> Iterator[tuple[httpx.Client, int, Path, float]]:
    """Yield an authenticated session after a successful health probe."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False, timeout=120
    ) as client:
        start = monotonic()
        proc = subprocess.Popen(
            ["robotorchan-api", "serve", "--port", str(port), "--data-dir", str(root)],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout
            path = Path(proc.stdout.readline().strip().split(": ", 1)[1])
            while monotonic() - start < 30 and proc.poll() is None:
                try:
                    if client.get(f"http://127.0.0.1:{port}/healthz").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                sleep(0.02)
            else:
                raise RuntimeError("Local API unavailable")
            elapsed = monotonic() - start
            client.headers["Authorization"] = "Bearer " + path.read_text().strip()
            yield client, proc.pid, path, elapsed
        finally:
            proc.terminate()
            proc.wait(timeout=60)
