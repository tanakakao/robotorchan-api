"""Authenticated catalog contracts with and without the optional engine."""

import asyncio
from importlib.util import find_spec
from typing import get_args

import httpx

from robotorchan_api import create_app
from robotorchan_api.settings import Settings


def test_catalog() -> None:
    asyncio.run(check_catalog())


async def check_catalog() -> None:
    config = Settings()
    transport = httpx.ASGITransport(app=create_app(config))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        base = "/api/v1/catalog"
        for suffix in ("", "/model", "/model/SingleTaskGP", "/model/SingleTaskGP/schema"):
            assert (await client.get(base + suffix)).status_code == 401
        client.headers["Authorization"] = "Bearer " + config.token.get_secret_value()
        root = (await client.get(base)).raise_for_status().json()
        if find_spec("robotorchan") is None:
            assert root == {"available": False, "discovery_kinds": [], "configuration_kinds": []}
            assert (await client.get(base + "/model")).status_code == 503
            return
        from robotorchan import configuration as c
        from robotorchan import discovery as d

        assert root["available"]
        assert root["discovery_kinds"] == list(get_args(d.ComponentKind))
        assert root["configuration_kinds"] == list(c.list_configuration_kinds())
        for suffix in ("/unknown", "/model/unknown", "/model/unknown/schema"):
            assert (await client.get(base + suffix)).status_code == 404
        identifiers = 0
        checked = set()
        for kind in sorted(set(root["configuration_kinds"] + root["discovery_kinds"])):
            discovered = set(d.list_components(kind)) if kind in root["discovery_kinds"] else set()
            direct = set(c.list_configurable_components(kind))
            url = f"{base}/{kind}"
            rows = (await client.get(url)).raise_for_status().json()
            assert [r["name"] for r in rows] == sorted(discovered | direct)
            identifiers += len(rows)
            for row in rows:
                name = row["name"]
                item = (await client.get(f"{url}/{name}")).raise_for_status().json()
                native = d.describe_component(kind, name) if name in discovered else None
                assert item.pop("discovery") == native
                assert item == row
                assert row["runtime_verified"] == (
                    name
                    in {
                        "model": {
                            "SingleTaskGP",
                            "BinarySingleTaskGPClassifier",
                            "SingleTaskMultiFidelityGP",
                        },
                        "acquisition": {
                            "qLogExpectedImprovement",
                            "qLogExpectedHypervolumeImprovement",
                            "PosteriorStandardDeviation",
                            "qNegIntegratedPosteriorVariance",
                            "qMultiFidelityLowerBoundMaxValueEntropy",
                        },
                        "optimizer": {"botorch", "sobol"},
                    }.get(kind, set())
                    and row["available"]
                )
                if native:
                    for key in (
                        "canonical_name",
                        "aliases",
                        "resolution_status",
                        "configuration_status",
                    ):
                        assert row[key] == native[key]
                assert row["available"] == (row["resolution_status"] == "resolved")
                target = name if name in direct else row["canonical_name"]
                if target not in direct:
                    assert row["schema_url"] is None
                    assert (await client.get(f"{url}/{name}/schema")).status_code == 404
                    continue
                link = row["schema_url"]
                assert link == f"{url}/{target}/schema"
                if link not in checked:
                    checked.add(link)
                    data = (await client.get(link)).raise_for_status().json()
                    assert data["properties"]["type"]["const"] == target
                    assert data["properties"]["kind"]["const"] == kind
                    if target == "SingleTaskGP":
                        assert data == c.configuration_schema(kind, target)
        assert identifiers == 651
        assert len(checked) == 525
