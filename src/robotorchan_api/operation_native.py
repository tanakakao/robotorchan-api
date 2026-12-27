"""Native calls for allowlisted operations. Loaded only inside a spawned job."""

import csv
import io

from . import model_native as native
from .datasets import ResourceError, parse
from .operation_contracts import (
    Decisions,
    Gradients,
    Moments,
    Monitoring,
    Rotor,
    Scenarios,
    Simulation,
    Trajectory,
)
from .outputs import trained_version
from .resources import Resources


def regression(store: Resources, key: str, body: Scenarios) -> Moments | Gradients:
    import torch
    from robotorchan.sensitivity import local_sensitivity
    from robotorchan.uq import propagate_uncertainty

    with store.transaction() as db:
        spec, trained, data = trained_version(db, body.model_id, body.version)
    x, y = native.training_data(store, spec)
    model = native.load_model(spec, trained, data, x, y)
    points = torch.tensor(body.points, dtype=torch.float64)
    if key == "sensitivity.local":
        result = local_sensitivity(model, points)
        return Gradients(inputs=spec.inputs, gradients=result.detach().tolist())
    with torch.no_grad():
        moments = propagate_uncertainty(model, points, include_model_uncertainty=True)
    return Moments(
        mean=moments.mean.item(),
        variance=moments.variance.item(),
        input_variance=moments.input_variance.item(),
        conditional_variance=moments.conditional_variance.item(),
    )


def monitoring(store: Resources, key: str, body: Monitoring) -> Decisions:
    import numpy as np
    from robotorchan_anomaly import MADDetector, RankCalibrator

    arrays = []
    with store.transaction() as db:
        expected = dict(
            db.execute("SELECT dataset_id,checksum FROM run_datasets WHERE run_id=?", (key,))
        )
    for ref in (body.training, body.calibration, body.evaluation):
        item, data = store.read(ref.dataset_id, ref.version)
        if item.checksum != expected[item.id]:
            raise ResourceError(503)
        indices = [[c.name for c in item.columns].index(name) for name in body.features]
        rows = parse(data, item.columns, store.settings)
        if any(isinstance(row[i], int) and abs(row[i]) > 2**53 for row in rows for i in indices):
            raise ValueError("Feature exceeds exact float64 integer range")
        arrays.append(np.asarray([[row[i] for i in indices] for row in rows], dtype=np.float64))
    train, calibration, evaluation = arrays
    detector = MADDetector(scale_floor=body.scale_floor).fit(train)
    reference = RankCalibrator(alpha=body.alpha, score_id="mad", profile_id=key).fit(
        detector.score_samples(calibration)
    )
    detected = reference.detect(detector.score_samples(evaluation))
    return Decisions(
        score=detected.score.tolist(),
        p_value=detected.p_value.tolist(),
        decision=detected.decision.tolist(),
        support=detected.support.tolist(),
        reason=detected.reason.tolist(),
    )


def rotor(body: Rotor) -> tuple[bytes, str]:
    import numpy as np
    from robotorchan_twin import Sensor, create_equipment, harmonic_force, measure, time_response

    equipment = create_equipment()
    times = np.arange(body.samples, dtype=np.float64) / body.sampling_rate_hz
    force = harmonic_force(
        equipment,
        times,
        node=2,
        direction="x",
        frequency_hz=body.frequency_hz,
        amplitude_n=body.amplitude_n,
    )
    response = time_response(equipment, body.rpm, times, force)
    sensor = Sensor("accel", node=0, noise_std=body.noise_std)
    measurement = measure(equipment, response, [sensor], seed=body.seed)["accel"]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["time_s", "acceleration"])
    writer.writerows(zip(measurement.time_s, measurement.values[:, 0], strict=True))
    return stream.getvalue().encode(), measurement.unit


def simulate(body: Simulation) -> Trajectory:
    import numpy as np
    from robotorchan_mpc import Box, HorizonProblem, LinearDynamics, LinearPlant, QuadraticCost
    from robotorchan_mpc.linear_mpc import LinearMPC

    one = np.eye(1)
    model = LinearDynamics(one, one, 1.0)
    plant = LinearPlant(model, np.array([body.initial]))
    controller = LinearMPC()
    states = [body.initial]
    times = [plant.time]
    actions = []
    previous = np.zeros(1)
    for _ in range(body.steps):
        problem = HorizonProblem(
            model=model,
            model_version="integrator-v1",
            x0=plant.state,
            previous=previous,
            x_ref=np.zeros((body.horizon + 1, 1)),
            u_ref=np.zeros((body.horizon, 1)),
            cost=QuadraticCost(one, one, one),
            state_bounds=Box(np.array([-10.0]), np.array([10.0])),
            input_bounds=Box(np.array([-body.input_limit]), np.array([body.input_limit])),
        )
        action = controller.solve(problem).action
        if action is None:
            raise ValueError("No feasible control")
        states.append(float(plant.step(action)[0]))
        actions.append(float(action[0]))
        times.append(plant.time)
        previous = action
    return Trajectory(time_s=times, states=states, actions=actions)
