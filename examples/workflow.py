"""Run with the token file path printed by robotorchan-api serve."""

import argparse
from pathlib import Path

from robotorchan_api.client import Client
from robotorchan_api.datasets import Column, ProjectInput, Upload
from robotorchan_api.model_contracts import ModelInput
from robotorchan_api.workflow_contracts import Graph, Edge, Train, UQ, Definition


def prepare(client: Client) -> Definition:
    """Fit a quadratic response and propagate three equally weighted scenarios."""
    project = client.project(ProjectInput(name="Quadratic response"))
    data = client.upload(
        project.id,
        Upload(name="curve", columns=[Column(name="x"), Column(name="y", role="target")]),
        b"x,y\n0,0\n1,1\n2,4\n3,9\n",
    )
    model = client.model(
        project.id,
        ModelInput(
            dataset_id=data.id,
            dataset_version=data.version,
            type="SingleTaskGP",
            inputs=["x"],
            target="y",
        ),
    )
    return client.register(
        project.id,
        Graph(
            nodes=[
                Train(id="learn", operation="fit", model_id=model.id, seed=17),
                UQ(id="moments", operation="uq.propagate", points=[[0.5], [1.5], [2.5]]),
            ],
            edges=[Edge(source="learn", output="trained", target="moments", input="model")],
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("token_file", type=Path)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with Client(args.token_file.read_text(), port=args.port, timeout=90) as client:
        graph = prepare(client)
        run = client.start(graph.id, graph.version, request_key=graph.id)
        print(run.id, flush=True)
        result = client.wait(run.id)
        if result.status != "succeeded":
            raise SystemExit(result.model_dump_json())
        print(client.job(result.nodes["moments"].job_id).result)
