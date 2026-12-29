"""The sales book: nothing is sold until every check has current evidence."""

import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from qalea import store

BOOK = json.loads((Path(__file__).parents[1] / "commerce.json").read_text("utf-8"))
NOW = dt.date(2026, 12, 29)
CLEARED = dict(
    status="cleared",
    reviewer="owner",
    reviewedAt="2026-12-01",
    expiresAt="2027-06-01",
    evidence=["c-1"],
    note="",
)


def day(value):
    try:
        return dt.date.fromisoformat(value or "")
    except ValueError:
        return None


def cleared(check, today):
    reviewed, expires = day(check["reviewedAt"]), day(check["expiresAt"])
    return bool(
        check["status"] == "cleared"
        and (check["reviewer"] or "").strip()
        and any(item.strip() for item in check["evidence"])
        and reviewed
        and expires
        and reviewed <= today <= expires
    )


def blockers(product, today):
    missing = [k for k, c in product["checks"].items() if not cleared(c, today)]
    return missing or ([] if product["checks"] else ["no_checks"])


def test_complete_evidence_passes():
    assert blockers({"checks": {"a": CLEARED}}, NOW) == []
    assert blockers({"checks": {}}, NOW) == ["no_checks"]


@pytest.mark.parametrize(
    "patch",
    [
        {"status": "unverified"},
        {"reviewer": None},
        {"evidence": []},
        {"evidence": [" "]},
        {"expiresAt": None},
        {"expiresAt": "2026-12-28"},
        {"reviewedAt": "2027-01-01"},
    ],
)
def test_any_gap_blocks(patch):
    assert blockers({"checks": {"a": {**CLEARED, **patch}}}, NOW) == ["a"]


def test_nothing_is_released_with_a_gap():
    for product in BOOK["products"]:
        if product["status"] != "blocked":
            assert blockers(product, dt.date.today()) == [], product["id"]


def test_every_check_is_needed():
    product = copy.deepcopy(BOOK["products"][0])
    for name in product["checks"]:
        product["checks"] = {k: CLEARED for k in product["checks"]}
        product["checks"][name] = {**CLEARED, "status": "unverified"}
        assert blockers(product, NOW) == [name]


def test_status_stays_research_only(monkeypatch, tmp_path):
    monkeypatch.setenv("QALEA_DB", str(tmp_path / "q.sqlite3"))
    assert store.status()["research_only"] is True
