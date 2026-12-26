"""Contract and installed CLI checks."""

import asyncio
import socket
import subprocess
import time
from importlib.metadata import version
from pathlib import Path

import httpx
import pytest

from robotorchan_api import create_app


def test_openapi_and_host_policy() -> None:
    asyncio.run(check_contract())


async def check_contract() -> None:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        schema = (await client.get("/openapi.json")).raise_for_status().json()
        assert schema["info"]["version"] == version("robotorchan-api")
        success = schema["paths"]["/healthz"]["get"]["responses"]["200"]
        assert (
            success["content"]["application/json"]["schema"]["$ref"]
            == "#/components/schemas/Health"
        )
        assert (
            await client.get("/healthz", headers={"Host": "external.example"})
        ).status_code == 400
        assert (await client.post("/healthz")).status_code == 405
        response = await client.get("/healthz", headers={"Origin": "https://external.example"})
        assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("args", [["--host", "0.0.0.0"], ["--port", "65536"], ["--port", "0"]])
def test_invalid_bind(args: list[str]) -> None:
    result = subprocess.run(["robotorchan-api", "serve", *args], timeout=10)
    assert result.returncode == 2


def test_cli_health(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        ["robotorchan-api", "serve", "--port", str(port), "--data-dir", str(tmp_path)]
    )
    try:
        deadline = time.monotonic() + 15
        with httpx.Client(trust_env=False, timeout=2) as client:
            while time.monotonic() < deadline:
                assert process.poll() is None, "CLI exited during startup"
                try:
                    response = client.get(f"http://127.0.0.1:{port}/healthz")
                except httpx.ConnectError:
                    time.sleep(0.1)
                    continue
                assert response.status_code == 200
                assert response.json() == {"status": "ok"}
                return
        pytest.fail("No HTTP response within startup deadline")
    finally:
        process.kill()
        process.wait(timeout=5)
