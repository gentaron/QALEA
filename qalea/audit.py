"""Parallel audit of non-secret batch reports. No SDK or database on workers."""

import json
import os
import sys

from .store import reports


def audit_one(r):
    h = r["health"]
    if not h:
        return {"batch": r["id"], "pending": True}
    return dict(
        batch=r["id"],
        qubit=r["qubit"],
        state=r["state"],
        bias=h["bias"],
        lag=h["max_lag_deviation"],
        flagged=not h["passed"] or (h.get("ai_score") is not None and h.get("ai_score") < 0),
    )


def summarize(rows):
    checked = [r for r in rows if not r.get("pending")]
    return dict(
        checked=len(checked),
        pending=len(rows) - len(checked),
        flagged=[r["batch"] for r in checked if r["flagged"]],
        max_bias=max((r["bias"] for r in checked), default=None),
        max_lag=max((r["lag"] for r in checked), default=None),
    )


def process_audit(rows):
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=2) as workers:
        return summarize(list(workers.map(audit_one, rows)))


def ray_audit(rows):
    import ray

    workers = 1 if os.environ.get("AUDIT_WORKERS") == "1" else 2
    print(f"Ray audit worker budget {workers}", file=sys.stderr)
    ray.init(address="local", num_cpus=workers, include_dashboard=False, log_to_driver=False)
    try:
        worker = ray.remote(audit_one)
        return summarize(ray.get([worker.remote(r) for r in rows]))
    finally:
        ray.shutdown()


def lattice():
    import covalent as ct

    task = ct.electron(executor="local")(audit_one)
    finish = ct.electron(executor="local")(summarize)

    @ct.lattice(executor="local")
    def flow(rows):
        return finish([task(r) for r in rows])

    return flow


def covalent_audit(rows):
    import covalent as ct

    result = ct.get_result(ct.dispatch(lattice())(rows), wait=True)
    if str(result.status).upper() != "COMPLETED":
        raise RuntimeError("audit failed")
    return result.result


if __name__ == "__main__":
    import os

    for name in ("IQM_TOKEN", "QALEA_API_KEY"):
        os.environ.pop(name, None)
    engines = {
        "local": lambda rows: summarize(list(map(audit_one, rows))),
        "ray": ray_audit,
        "process": process_audit,
        "covalent": covalent_audit,
    }
    print(json.dumps(engines[sys.argv[1]](reports())))
