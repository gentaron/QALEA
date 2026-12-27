import json
import sys
from qalea.audit import audit_one, summarize, process_audit

def test_audit_one_missing_ai_score():
    row = {
        "id": "batch1",
        "qubit": "Q0",
        "state": "ready",
        "health": {
            "passed": True,
            "bias": 0.1,
            "max_lag_deviation": 5,
            # 'ai_score' omitted intentionally
        },
    }
    result = audit_one(row)
    assert result["batch"] == "batch1"
    assert result["flagged"] is False

def test_process_audit_with_missing_ai_score():
    rows = [
        {
            "id": "b1",
            "qubit": "Q0",
            "state": "ready",
            "health": {"passed": True, "bias": 0.1, "max_lag_deviation": 2},
        },
        {
            "id": "b2",
            "qubit": "Q1",
            "state": "ready",
            "health": {"passed": False, "bias": 0.2, "max_lag_deviation": 3},
        },
    ]
    summary = process_audit(rows)
    assert summary["checked"] == 2
    assert summary["flagged"] == ["b2"]

if __name__ == "__main__":
    test_audit_one_missing_ai_score()
    test_process_audit_with_missing_ai_score()
    print("All tests passed")
