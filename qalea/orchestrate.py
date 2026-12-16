"""Covalent orchestrates fixed synthetic tasks only; never send the ledger to its server."""

import json
import os
import subprocess  # fixed argv, no shell  # nosec B404
import sys
from pathlib import Path


def control(source, python, root):
    if source not in ("iid", "sticky"):
        raise ValueError("controls only")
    env = {
        k: os.environ[k]
        for k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP")
        if k in os.environ
    }
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", HF_HUB_OFFLINE="1")
    run = subprocess.run(  # fixed argv  # noqa: S603  # nosec B603
        [python, "-m", "qalea.experiment", source, "--full"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=240,
    )
    return json.loads(run.stdout)


def compare(a, b):
    if a["source"] != "synthetic_iid" or b["source"] != "synthetic_sticky":
        raise ValueError("invalid controls")
    return {
        "iid": a,
        "sticky": b,
        "controls_passed": not a["signals"] and "repeat" in b["signals"],
    }


def graph():
    import covalent as ct

    run = ct.electron(executor="local")(control)
    final = ct.electron(executor="local")(compare)

    @ct.lattice(executor="local")
    def workflow(python, root):
        return final(run("iid", python, root), run("sticky", python, root))

    return workflow


def main():
    import covalent as ct

    root = Path(__file__).resolve().parents[1]
    python = Path(sys.argv[1]).absolute()
    if not python.is_file():
        raise ValueError("supply the QALEA venv Python executable")
    job = ct.dispatch(graph())(str(python), str(root))
    print("Covalent dispatch", job, file=sys.stderr)
    result = ct.get_result(job, wait=True)
    if str(result.status).upper() != "COMPLETED":
        raise RuntimeError("Covalent control workflow failed")
    print(json.dumps(result.result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
