"""Only an interactive operator can authorize a single physical experiment."""

import math
import os
import secrets
import sys
import time
from decimal import Decimal
from getpass import getpass
from uuid import UUID, uuid4

from . import store
from .core import SHOTS


def connect():
    from iqm.qiskit_iqm import IQMProvider

    key = os.environ.pop("IQM_TOKEN", "") or (
        getpass("IQM token: ") if sys.stdin.isatty() else ""
    )
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or any(c.isspace() for c in key)
    ):
        raise ValueError("IQM_TOKEN missing or malformed")
    backend = IQMProvider(
        "https://resonance.iqm.tech", quantum_computer="garnet", token=key
    ).get_backend()
    if backend.name != "garnet":
        raise ValueError("wrong device")
    return backend


def circuit(backend, q):
    from qiskit import QuantumCircuit

    arch = backend.target.iqm_dqa
    if q not in arch.qubits or not all(
        (q,) in arch.gates[g].loci for g in ["prx", "measure"]
    ):
        raise ValueError("uncalibrated qubit")
    ix = backend.qubit_name_to_index(q)
    qc = QuantumCircuit(backend.num_qubits, 1)
    qc.r(math.pi / 2, math.pi / 2, ix)
    qc.measure(ix, 0)
    ops = list(backend.serialize_circuit(qc).instructions)
    if [(op.name, tuple(op.locus)) for op in ops] != [
        ("prx", (q,)),
        ("measure", (q,)),
    ] or not math.isclose(ops[0].args["angle"], math.pi / 2):
        raise ValueError("invalid native circuit")
    backend.create_circuit_job_definition(qc, shots=SHOTS)
    return qc, str(arch.calibration_set_id)


def approve(cal, q):
    start = time.monotonic()
    print(
        f"Garnet {cal} {q}, one circuit x {SHOTS}. Verify Starter-only account, no paid funds, automatic billing, or concurrent jobs. Unknown costs: stop."
    )
    if input("Verified plan: ").strip() != "Starter":
        raise ValueError("Starter only")
    balance = Decimal(input("Free credits remaining: "))
    limit = Decimal(input("Verified job upper bound (credits): "))
    if not 0 < limit <= balance <= 30:
        raise ValueError("no verified budget")
    challenge = "SUBMIT " + secrets.token_hex(4)
    if (
        input(f"Type {challenge} to authorize once: ") != challenge
        or time.monotonic() - start > 120
    ):
        raise ValueError("cancelled or expired")
    return start


def accept(row, job):
    uid = row["job"]
    if str(UUID(job.job_id())) != uid:
        raise ValueError("wrong provider job")
    result = job.result(timeout=180, cancel_after_timeout=False)
    if (
        not result.success
        or str(result.job_id) != uid
        or result.backend_name != "garnet"
        or len(result.results) != 1
    ):
        raise ValueError("unexpected result")
    exp = result.results[0]
    if (
        not exp.success
        or exp.shots != SHOTS
        or str(getattr(exp, "calibration_set_id", None)) != row["calibration"]
    ):
        raise ValueError("calibration or shot mismatch")
    memory = result.get_memory(0)
    if len(memory) != SHOTS or any(x not in ("0", "1") for x in memory):
        raise ValueError("bad ordered shots")
    from collections import Counter

    if dict(Counter(memory)) != dict(result.get_counts(0)):
        raise ValueError("inconsistent counts")
    return store.record(row["id"], uid, "".join(memory))


def run(q, submit=False):
    if submit and (
        not sys.stdin.isatty() or not sys.stderr.isatty() or os.getenv("CI")
    ):
        raise ValueError("interactive submission only")
    backend = connect()
    qc, cal = circuit(backend, q)
    if not submit:
        return dict(
            device="garnet", calibration=cal, qubit=q, shots=SHOTS, submitted=False
        )
    start = approve(cal, q)
    if (
        str(backend.client.get_dynamic_quantum_architecture().calibration_set_id) != cal
        or time.monotonic() - start > 120
    ):
        raise ValueError("expired plan")
    b = str(uuid4())
    store.reserve(b, cal, q)
    print("batch", b, flush=True)
    job = backend.run(qc, shots=SHOTS, use_timeslot=False, memory=True)
    uid = str(UUID(job.job_id()))
    print("job", uid, flush=True)
    store.attach(b, uid)
    return accept(store.pending(b), job)


def resume(b):
    row = store.pending(b)
    return accept(row, connect().retrieve_job(row["job"], memory=True))
