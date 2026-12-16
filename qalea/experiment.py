"""Bounded, offline experiments. Never dispatch an IQM job or consume seeds."""

import argparse
import hashlib
import json
import os
import random
import time

from . import store
from .core import SHOTS
from .models import BASIC, FULL, WINDOW, fit_one


def synthetic(kind, count=4):
    if kind not in ("iid", "sticky") or not 3 <= count <= 16:
        raise ValueError("invalid control")
    rng = random.Random(74451)  # reproducible synthetic control  # noqa: S311  # nosec B311
    rows = []
    for _ in range(count):
        bit = rng.getrandbits(1)
        out = []
        for _ in range(SHOTS):
            if kind == "iid":
                bit = rng.getrandbits(1)
            elif rng.random() < 0.2:
                bit = 1 - bit
            out.append(str(bit))
        rows.append("".join(out))
    return rows


def measurements(qubit, calibration, confirm, column=None):
    if "," in qubit and not column:
        raise ValueError("use a single qubit for next-bit training")
    names = qubit.split(",")
    index = names.index(column or qubit)
    # Reserve ALL eligible batches irrespective of pass/fail to avoid cherry-picking.
    with store.transaction() as db:
        rows = db.execute(
            """SELECT id,raw,digest,state FROM batches
          WHERE qubit=? AND calibration=? AND job IS NOT NULL
          AND state IN ('review','quarantined','research')
          ORDER BY created DESC,id DESC LIMIT 16""",
            (qubit, calibration),
        ).fetchall()[::-1]
        if len(rows) < 3:
            raise ValueError(
                "need at least 3 complete unreleased batches for the same qubit and calibration"
            )
        if any(
            not r["raw"] or hashlib.sha256(r["raw"].encode()).hexdigest() != r["digest"]
            for r in rows
        ):
            raise ValueError("receipt integrity failed")
        if not confirm:
            raise ValueError(
                "use --reserve-for-research to permanently exclude the selected batches from delivery"
            )
        db.executemany(
            "UPDATE batches SET state='research' WHERE id=? AND state='review'",
            [(r["id"],) for r in rows],
        )
        return [r["raw"][index :: len(names)] for r in rows], [r["id"] for r in rows]


def split(rows):
    if not 3 <= len(rows) <= 16 or len(set(rows)) != len(rows):
        raise ValueError("require 3-16 unique batches")
    cut = len(rows) - max(1, len(rows) // 4)
    return rows[:cut], rows[cut:]


def evaluate(rows, models, engine, device="cpu"):
    train, test = split(rows)
    if device not in ("cpu", "cuda") or (device == "cuda" and engine != "serial"):
        raise ValueError("GPU requires serial scheduling")
    if engine == "process":
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context

        with ProcessPoolExecutor(
            max_workers=2, mp_context=get_context("spawn")
        ) as pool:
            jobs = [pool.submit(fit_one, name, train, test) for name in models]
            results = [job.result() for job in jobs]
    elif engine == "serial":
        results = [fit_one(name, train, test, device) for name in models]
    else:
        raise ValueError("unknown engine")
    return summarize(results, len(train), len(test))


def summarize(results, ntrain, ntest):
    tests = [r for r in results if r["task"] == "next_bit"]
    for r in tests:
        r["p_adjusted"] = min(1.0, len(tests) * r["p_iid_fair"])
    return dict(
        train_batches=ntrain,
        test_batches=ntest,
        window=WINDOW,
        models=results,
        signals=[r["model"] for r in tests if r["p_adjusted"] < 0.01],
        entropy_certified=False,
    )


def recommend(reports):
    """Rank current calibration only by posterior upper bound on health failure."""
    from scipy.stats import beta

    complete = [r for r in reports if r["health"]]
    if not complete:
        return {"status": "insufficient_data", "candidates": []}
    cal = complete[0]["calibration"]
    from .parallel import placement

    joint = next(
        (r for r in complete if r["calibration"] == cal and "conflicts" in r["health"]),
        None,
    )
    groups = {}
    for r in complete:
        if r["calibration"] != cal:
            continue
        h = r["health"]
        if "columns" in h:
            continue
        groups.setdefault(r["qubit"], []).append(
            not h["passed"] or (h["ai_score"] is not None and h["ai_score"] < 0)
        )
    scores = []
    for q, flags in groups.items():
        n = len(flags)
        k = sum(flags)
        if n >= 3:
            scores.append(
                dict(
                    qubit=q,
                    batches=n,
                    flags=k,
                    upper95=float(beta.ppf(0.95, k + 1, n - k + 1)),
                )
            )
    scores.sort(key=lambda r: (r["upper95"], r["qubit"]))
    return dict(
        status="advisory" if len(scores) >= 2 else "insufficient_data",
        calibration=cal,
        candidates=scores,
        parallel_suggestion=placement(joint["health"]) if joint else None,
        suggested_qubit=scores[0]["qubit"]
        if len(scores) >= 2 and scores[0]["upper95"] < scores[1]["upper95"]
        else None,
    )


def ensure(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS experiments(seq INTEGER PRIMARY KEY, created REAL, report TEXT NOT NULL)"
    )


def latest():
    with store.transaction() as db:
        ensure(db)
        row = db.execute(
            "SELECT report FROM experiments ORDER BY seq DESC LIMIT 1"
        ).fetchone()
    return json.loads(row[0]) if row else {"status": "no_measurement_experiment"}


def measured(qubit, calibration, reserve, models, engine, device, column=None):
    rows, ids = measurements(qubit, calibration, reserve, column)
    result = evaluate(rows, models, engine, device)
    result.update(
        source="iqm_ledger",
        device=device,
        engine=engine,
        calibration=calibration,
        qubit=qubit,
        column=column or qubit,
        batches=ids,
        created=time.time(),
    )
    with store.transaction() as db:
        ensure(db)
        db.execute(
            "INSERT INTO experiments(created,report) VALUES (?,?)",
            (result["created"], json.dumps(result, allow_nan=False)),
        )
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "source", choices=["iid", "sticky", "measured", "recommend", "latest"]
    )
    p.add_argument("--full", action="store_true")
    p.add_argument("--engine", choices=["serial", "process"], default="serial")
    p.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    p.add_argument("--qubit")
    p.add_argument("--column")
    p.add_argument("--calibration")
    p.add_argument("--reserve-for-research", action="store_true")
    p.add_argument("--qwen-dir")
    a = p.parse_args()
    for name in ("IQM_TOKEN", "QALEA_API_KEY"):
        os.environ.pop(name, None)
    models = FULL if a.full else BASIC
    if a.full:
        import importlib.util

        if any(importlib.util.find_spec(n) is None for n in ("torch", "xgboost")):
            p.error("install torch and xgboost-cpu first")
    if a.device == "cuda":
        import torch

        if not a.full or not torch.cuda.is_available() or a.engine != "serial":
            p.error("CUDA requires --full, local GPU and serial engine")
    if a.source == "measured":
        if not a.qubit or not a.calibration:
            p.error("specify --qubit and --calibration")
        try:
            result = measured(
                a.qubit,
                a.calibration,
                a.reserve_for_research,
                models,
                a.engine,
                a.device,
                a.column,
            )
        except ValueError as e:
            p.error(str(e))
    elif a.source == "recommend":
        result = recommend(store.reports())
    elif a.source == "latest":
        result = latest()
    else:
        result = dict(
            source="synthetic_" + a.source,
            device=a.device,
            engine=a.engine,
            **evaluate(synthetic(a.source), models, a.engine, a.device),
        )
    if a.qwen_dir:
        from .explain import explain

        result["unverified_model_comment"] = explain(result, a.qwen_dir)
    print(json.dumps(result, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
