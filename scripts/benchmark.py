"""Release benchmark. Run from the pinned CPU environment with psutil."""

import json
import platform
import subprocess
import sys
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep

import psutil
from local_server import serve

X = [[i / 9, j / 9] for i in range(10) for j in range(10)]
Y = [[x * x + z] for x, z in X]
POINTS = [[(i + 0.5) / 10, (j + 0.5) / 10] for i in range(10) for j in range(10)]


def sample(call: Callable) -> dict:
    n = 20
    call()
    times = []
    for _ in range(n):
        start = monotonic()
        call()
        times.append((monotonic() - start) * 1000)
    return {"n": n, "median_ms": median(times), "p95_ms": sorted(times)[18]}


@contextmanager
def memory(pid: int):
    process = psutil.Process(pid)
    stop = Event()
    peak = [0]

    def monitor():
        while not stop.is_set():
            rss = 0
            for p in [process, *process.children(recursive=True)]:
                try:
                    rss += p.memory_info().rss
                except psutil.NoSuchProcess:
                    continue
            peak[0] = max(peak[0], rss / 2**20)
            stop.wait(0.05)

    thread = Thread(target=monitor)
    thread.start()
    try:
        yield peak
    finally:
        stop.set()
        thread.join()


def native() -> dict:
    with memory(psutil.Process().pid) as rss:
        start = monotonic()
        import torch
        from robotorchan.models import get_model_constructor

        torch.set_num_threads(1)
        torch.manual_seed(0)
        x = torch.tensor(X, dtype=torch.float64)
        gp = get_model_constructor("SingleTaskGP")(train_X=x, train_Y=x.new_tensor(Y))
        gp.fit(optimizer_kwargs={"options": {"maxiter": 100}})
        gp.eval()
        fit = monotonic() - start

        def predict():
            with torch.no_grad():
                posterior = gp.posterior(x.new_tensor(POINTS))
                return posterior.mean.tolist(), posterior.variance.tolist()

        prediction = sample(predict)
        expected = predict()
    return dict(fit_s=fit, predict=prediction, rss_mib=rss[0], expected=expected)


def benchmark(root: Path) -> dict:
    import numpy as np

    baseline = json.loads(subprocess.check_output([sys.executable, __file__, "native"], text=True))
    expected = baseline.pop("expected")
    with serve(root) as (c, pid, _, startup), memory(pid) as rss:

        def post(route, body):
            return c.post(route, json=body).raise_for_status().json()

        catalog = c.get("catalog").raise_for_status().json()
        kinds = sorted(set(catalog["configuration_kinds"] + catalog["discovery_kinds"]))

        def listing():
            assert sum(len(c.get("catalog/" + k).raise_for_status().json()) for k in kinds) == 651

        listings = sample(listing)
        base = "projects/" + post("projects", {"name": "benchmark"})["id"] + "/"
        csv = "x,z,y\n" + "".join(f"{x},{z},{y}\n" for (x, z), (y,) in zip(X, Y, strict=True))
        meta = {
            "name": "grid",
            "columns": [{"name": "x"}, {"name": "z"}, {"name": "y", "role": "target"}],
        }
        data = (
            c.post(
                base + "datasets",
                files={"file": ("grid.csv", csv)},
                data={"metadata": json.dumps(meta)},
            )
            .raise_for_status()
            .json()
        )

        def register():
            return (
                "models/"
                + post(
                    base + "models",
                    {
                        "type": "SingleTaskGP",
                        "dataset_id": data["id"],
                        "dataset_version": 1,
                        "inputs": ["x", "z"],
                        "target": "y",
                    },
                )["id"]
            )

        model = register()
        start = monotonic()
        job = post(model + "/fit", {"seed": 0})
        while monotonic() - start < 180:
            job = c.get("jobs/" + job["id"]).raise_for_status().json()
            if job["status"] not in ("queued", "running"):
                break
            sleep(0.05)
        assert job["status"] == "succeeded", job
        fit = monotonic() - start

        def predict():
            return post(model + "/predict", {"version": 1, "points": POINTS})

        prediction = sample(predict)
        actual = predict()
        np.testing.assert_allclose(
            [actual["mean"], actual["variance"]], expected, rtol=1e-5, atol=1e-7
        )
        stored = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        # Measure fresh submissions, cancelling each outside the timed interval.
        durations = []
        for i in range(21):
            path = register() + "/fit"
            start = monotonic()
            key = post(path, {"seed": 0})["id"]
            elapsed = monotonic() - start
            if i:
                durations.append(elapsed * 1000)
            post(f"jobs/{key}/cancel", {})
        acceptance = {"n": 20, "median_ms": median(durations), "p95_ms": sorted(durations)[18]}
    return dict(
        python=platform.python_version(),
        system=platform.system(),
        native=baseline,
        startup_s=startup,
        catalog=listings,
        acceptance=acceptance,
        fit_s=fit,
        predict=prediction,
        rss_mib=rss[0],
        stored_bytes=stored,
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(
            json.dumps(native() if sys.argv[1:] == ["native"] else benchmark(Path(tmp)), indent=2)
        )
