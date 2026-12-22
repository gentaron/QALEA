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
    if len(set(names)) != width:
        raise ValueError("duplicate measurement column")
    columns = [raw[i::width] for i in range(width)]
    checks = [check(col) for col in columns]
    packed = [int(col, 2) for col in columns]
    pairs = []
    for i, j in combinations(range(width), 2):
        # Pearson correlation of binary columns (phi coefficient).
        n1, n2 = checks[i]["ones"], checks[j]["ones"]
        both = (packed[i] & packed[j]).bit_count()
        denominator = math.sqrt(n1 * n2 * (SHOTS - n1) * (SHOTS - n2))
        rho = (SHOTS * both - n1 * n2) / denominator if denominator else 1.0
        pairs.append((abs(rho), i, j))
    peak, i, j = max(pairs)
    report = dict(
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
    report["recommended_columns"] = placement(report)
    return report


def placement(report):
    """Maximum compatible subset of passing columns, for up to 20 qubits.

    Prefer smaller deviations then name on ties. This is a research
    recommendation only and never changes the original batch verdict.
    """
    cols = report["columns"]
    if len(cols) > 20:
        raise ValueError("expected at most 20 columns")

    def quality(q):
        h = cols[q]
        return max(h["bias"], h["max_lag_deviation"]), q

    names = sorted((q for q in cols if cols[q]["passed"]), key=quality)
    bits = {q: 1 << i for i, q in enumerate(names)}
    blocked = [0] * len(names)
    for a, b in report["conflicts"]:
        if a not in cols or b not in cols or a == b:
            raise ValueError("invalid conflict")
        if a in bits and b in bits:
            blocked[bits[a].bit_length() - 1] |= bits[b]
            blocked[bits[b].bit_length() - 1] |= bits[a]

    best = 0

    def search(pool, chosen):
        nonlocal best
        if chosen.bit_count() + pool.bit_count() <= best.bit_count():
            return
        if not pool:
            best = chosen
            return
        # Include the highest-priority available column first. Equal-size
        # later solutions cannot improve the lexicographic tie break.
        bit = pool & -pool
        rest = pool ^ bit
        search(rest & ~blocked[bit.bit_length() - 1], chosen | bit)
        search(rest, chosen)

    search((1 << len(names)) - 1, 0)
    return [q for q in names if bits[q] & best]
