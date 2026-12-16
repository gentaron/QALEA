"""One native π/2 rotation per selected qubit. No entangling or feedback gates."""

import math
from itertools import combinations

from .core import SHOTS, check


def eligible(arch):
    available = [
        q
        for q in arch.qubits
        if all((q,) in arch.gates[g].loci for g in ("prx", "measure"))
    ]
    return sorted(available, key=lambda q: int(q[2:]))


def compile_batch(backend, selection):
    from qiskit import QuantumCircuit

    arch = backend.target.iqm_dqa
    allowed = eligible(arch)
    names = selection.split(",")
    if (
        not 1 <= len(names) <= 20
        or len(set(names)) != len(names)
        or not set(names) <= set(allowed)
    ):
        raise ValueError("select unique, calibrated Garnet qubits")
    indexes = [backend.qubit_name_to_index(q) for q in names]
    qc = QuantumCircuit(backend.num_qubits, len(names))
    for ix in indexes:
        qc.r(math.pi / 2, math.pi / 2, ix)
    for i, ix in enumerate(indexes):
        qc.measure(ix, i)
    ops = list(backend.serialize_circuit(qc).instructions)
    if [(op.name, tuple(op.locus)) for op in ops] != [
        (g, (q,)) for g in ("prx", "measure") for q in names
    ]:
        raise ValueError("native mapping mismatch")
    if not all(math.isclose(o.args["angle"], math.pi / 2) for o in ops[: len(names)]):
        raise ValueError("unexpected rotation")
    backend.create_circuit_job_definition(qc, shots=SHOTS)
    return qc, str(arch.calibration_set_id)


def screen(raw, names):
    width = len(names)
    if not 2 <= width <= 20 or len(raw) != SHOTS * width or set(raw) - set("01"):
        raise ValueError("invalid joint memory")
    columns = [raw[i::width] for i in range(width)]
    checks = [check(col) for col in columns]
    pairs = []
    for i, j in combinations(range(width), 2):
        # Pearson correlation of binary columns (phi coefficient).
        a, b = columns[i], columns[j]
        n1, n2 = checks[i]["ones"], checks[j]["ones"]
        both = (int(a, 2) & int(b, 2)).bit_count()
        denominator = math.sqrt(n1 * n2 * (SHOTS - n1) * (SHOTS - n2))
        rho = (SHOTS * both - n1 * n2) / denominator if denominator else 1.0
        pairs.append((abs(rho), i, j))
    peak, i, j = max(pairs)
    return dict(
        width=width,
        columns=dict(zip(names, checks, strict=True)),
        max_pair_abs_phi=peak,
        worst_pair=[names[i], names[j]],
        conflicts=[[names[a], names[b]] for rho, a, b in pairs if rho > 0.1],
        pairs=len(pairs),
        passed=all(c["passed"] for c in checks) and peak <= 0.1,
        ai_score=None,
        baseline_batches=0,
        bias=max(c["bias"] for c in checks),
        max_lag_deviation=max(c["max_lag_deviation"] for c in checks),
        longest_run=max(c["longest_run"] for c in checks),
        max_window_deviation=max(c["max_window_deviation"] for c in checks),
    )


def placement(report):
    """Select a conflict-free subset by minimum remaining degree then worst deviation."""
    cols = report["columns"]
    pool = {q for q, h in cols.items() if h["passed"]}
    edges = [set(p) for p in report["conflicts"]]
    chosen = []
    while pool:

        def order(q):
            h = cols[q]
            degree = sum(q in edge and edge <= pool for edge in edges)
            return (degree, max(h["bias"], h["max_lag_deviation"]), q)

        q = min(pool, key=order)
        chosen.append(q)
        pool.remove(q)
        for edge in edges:
            if q in edge:
                pool.difference_update(edge)
    return chosen
