"""HTTP contracts compared with the actual pinned CPU engine."""

import asyncio
from dataclasses import asdict
from importlib.util import find_spec

import httpx
from fastapi.encoders import jsonable_encoder

from robotorchan_api import create_app
from robotorchan_api.settings import Settings

VALIDATE = "/api/v1/configurations/validate"
CHECK = "/api/v1/compatibility/check"
RECOMMEND = "/api/v1/workflows/recommend"
PROBLEM = {"purpose": "bayesian_optimization", "q": 1}
PAIR = {"problem": PROBLEM, "model": "SingleTaskGP", "acquisition": "qLogExpectedImprovement"}
DESCRIPTOR = {
    "version": 1,
    "kind": "model",
    "type": "SingleTaskGP",
    "params": {"train_X": [[0.0], [1.0]], "train_Y": [[0.0], [1.0]]},
}


def test_static_http() -> None:
    asyncio.run(exercise())


async def exercise() -> None:
    config = Settings(max_body_bytes=2048)
    transport = httpx.ASGITransport(app=create_app(config))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        examples = {VALIDATE: {"descriptor": DESCRIPTOR}, CHECK: PAIR, RECOMMEND: PAIR}
        schema = (await client.get("/openapi.json")).json()
        for path, body in examples.items():
            assert schema["paths"][path]["post"]["security"]
            assert (await client.post(path, json=body)).status_code == 401
        client.headers["Authorization"] = "Bearer " + config.token.get_secret_value()

        async def chunks():
            yield b" " * 1500
            yield b" " * 1500

        assert (
            await client.post(
                VALIDATE, content=chunks(), headers={"Content-Type": "application/json"}
            )
        ).status_code == 413
        for problem in ({"q": True}, {"q": 1025}):
            assert (await client.post(CHECK, json={**PAIR, "problem": problem})).status_code == 422
        if find_spec("robotorchan") is None:
            for path, body in examples.items():
                assert (await client.post(path, json=body)).status_code == 503
            return
        from robotorchan import configuration, reproducibility, workflow

        data = (await client.post(VALIDATE, json=examples[VALIDATE])).raise_for_status().json()
        assert data["descriptor"] == configuration.validate_config(DESCRIPTOR)
        assert data["digest"] == reproducibility.configuration_digest(DESCRIPTOR)
        refs = {**DESCRIPTOR, "params": {"train_X": {"$ref": "X"}, "train_Y": {"$ref": "Y"}}}
        bindings = {
            key: {"resource": "dataset", "id": "test", "version": 1, "columns": [key]}
            for key in ("X", "Y")
        }
        result = (
            (await client.post(VALIDATE, json={"descriptor": refs, "bindings": bindings}))
            .raise_for_status()
            .json()
        )
        assert result["references"] == ["X", "Y"] and result["resources_checked"] is False
        for invalid in (
            refs,
            {**DESCRIPTOR, "kind": "invalid"},
            {**DESCRIPTOR, "type": "unknown"},
            {**DESCRIPTOR, "version": True},
            {**DESCRIPTOR, "params": {"train_X": "bad", "train_Y": []}},
        ):
            response = await client.post(VALIDATE, json={"descriptor": invalid})
            assert (
                response.status_code == 422
                and response.json()["request_id"] == response.headers["x-request-id"]
            )
        assert (
            await client.post(VALIDATE, json={"descriptor": DESCRIPTOR, "bindings": bindings})
        ).status_code == 422
        for problem in (
            {"purpose": "bad"},
            {**PROBLEM, "decoupled": True},
            {**PROBLEM, "robust": 1},
        ):
            assert (await client.post(CHECK, json={**PAIR, "problem": problem})).status_code == 422
        spec = workflow.ProblemSpec(**PROBLEM)
        for acquisition, status in [
            ("qLogExpectedImprovement", "conditional"),
            ("qExpectedHypervolumeImprovement", "incompatible"),
            ("unknown", "unknown"),
        ]:
            choices = {"model": "SingleTaskGP", "acquisition": acquisition}
            body = {"problem": PROBLEM, **choices}
            decision = (await client.post(CHECK, json=body)).raise_for_status().json()
            assert decision["status"] == status
            assert decision == jsonable_encoder(
                asdict(workflow.check_compatibility(spec, **choices))
            )
            expected = workflow.recommend(spec, **choices)
            assert (
                await client.post(RECOMMEND, json=body)
            ).raise_for_status().json() == jsonable_encoder(expected)
