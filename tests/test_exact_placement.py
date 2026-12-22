"""Verify exact placement against exhaustive enumeration without QPU access."""

from itertools import combinations

from qalea.parallel import placement, screen


def test_all_graphs_through_five_columns():
    for n in range(6):
        names = [f"QB{i}" for i in range(n)]
        edges = list(combinations(names, 2))
        cols = {
            q: {"passed": True, "bias": 0, "max_lag_deviation": 0}
            for q in reversed(names)
        }
        for mask in range(1 << len(edges)):
            bad = [e for k, e in enumerate(edges) if mask & (1 << k)]
            expected = next(
                list(group)
                for size in range(n, -1, -1)
                for group in combinations(names, size)
                if not any(a in group and b in group for a, b in bad)
            )
            assert placement({"columns": cols, "conflicts": bad}) == expected


def test_filter_and_quality_ties():
    cols = {
        q: {"passed": q != "C", "bias": bias, "max_lag_deviation": 0}
        for q, bias in zip("ABC", [0.02, 0.01, 0], strict=True)
    }
    assert placement({"columns": cols, "conflicts": [["A", "B"]]}) == ["B"]


def test_failed_batch_is_never_promoted():
    report = screen("0" * (4096 * 20), [f"QB{i}" for i in range(20)])
    assert report["pairs"] == 190
    assert not report["passed"]
    assert report["recommended_columns"] == []
