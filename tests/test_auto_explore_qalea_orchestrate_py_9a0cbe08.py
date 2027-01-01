import json
import pytest

from qalea.orchestrate import compare


def test_compare_valid_inputs():
    a = {"source": "iid", "signals": []}
    b = {"source": "sticky", "signals": ["repeat"]}
    result = compare(a, b)
    assert result["iid"] is a
    assert result["sticky"] is b
    assert result["controls_passed"] is True


def test_compare_invalid_source_raises():
    a = {"source": "bad", "signals": []}
    b = {"source": "sticky", "signals": []}
    with pytest.raises(ValueError):
        compare(a, b)
