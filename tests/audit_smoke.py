"""Run separately in the appropriate worker environment."""

import sys

from qalea.audit import covalent_audit, lattice, ray_audit

rows = [
    dict(
        id="a",
        qubit="QB1",
        state="review",
        health=dict(bias=0.01, max_lag_deviation=0.02, ai_score=None, passed=True),
    ),
    dict(id="b", health=None),
]
if sys.argv[1] == "graph":
    graph = lattice()
    graph.build_graph(rows)
    assert len(graph.transport_graph._graph.nodes) >= 2
    print("graph OK")
else:
    result = {"ray": ray_audit, "covalent": covalent_audit}[sys.argv[1]](rows)
    assert result == dict(checked=1, pending=1, flagged=[], max_bias=0.01, max_lag=0.02)
    print(result)
