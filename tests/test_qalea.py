import asyncio
import os
import random
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from qalea import core, device, store
from qalea.api import app


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("QALEA_DB", str(tmp_path / "q.sqlite3"))
    monkeypatch.setenv("QALEA_API_KEY", "a" * 40)
    monkeypatch.setenv("QALEA_ALLOWED_HOSTS", "testserver")
    monkeypatch.delenv("IQM_TOKEN", raising=False)
    from qalea import api

    api.failures.reset()
    api.requests.reset()


def fixture(seed=23):
    return format(random.Random(seed).getrandbits(4096), "04096b")


def put(b="x", bits=None):
    store.reserve(b, "c", "QB8")
    store.attach(b, b)
    return store.record(b, b, bits or fixture())


@pytest.mark.parametrize(
    "bits", ["0" * 4096, "01" * 2048, "0011" * 1024, "0" * 160 + fixture()[160:]]
)
def test_bad(bits):
    assert put(bits=bits)["state"] == "quarantined"
    with pytest.raises(ValueError):
        store.release("x", 256)


@pytest.mark.parametrize("bits", ["0", None, "0" * 4095 + "a"])
def test_length(bits):
    with pytest.raises(ValueError):
        core.check(bits)


def test_toeplitz():
    assert core.toeplitz("100", "0101", 2) == "01"
    for n in range(2, 16):
        a = fixture(n)[:n]
        s = fixture(n + 50)[: 2 * n - 1]
        expected = "".join(
            str(sum(int(v) * int(s[i + n - j - 1]) for j, v in enumerate(a)) % 2)
            for i in range(n)
        )
        assert core.toeplitz(a, s, n) == expected


def test_budget_and_replay():
    put()
    for k in [0, 255, 4097]:
        with pytest.raises(ValueError):
            store.release("x", k)
    assert store.release("x", 256) == 1
    with pytest.raises(ValueError):
        store.release("x", 256)
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        put("other")
    assert store.status()["available_blocks"] == 1


def test_concurrency():
    put()
    assert store.release("x", 1152) == 8

    def take(_):
        try:
            return store.take()["hex"]
        except store.Unavailable:
            return None

    with ThreadPoolExecutor(8) as pool:
        values = list(filter(None, pool.map(take, range(24))))
    assert len(set(values)) == len(values) == 8


def test_pending():
    store.reserve("id", "cal", "QB1")
    with pytest.raises(ValueError):
        store.reserve("other", "cal", "QB2")
    with pytest.raises(ValueError):
        store.pending("id")


def test_reject_ci(monkeypatch):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(device, "connect", lambda: pytest.fail("unexpected network"))
    with pytest.raises(ValueError):
        device.run("QB1", True)


def test_receipt():
    uid = str(uuid.uuid4())
    store.reserve("b", "cal", "QB8")
    store.attach("b", uid)
    bits = fixture()
    exp = NS(success=True, shots=4096, calibration_set_id="cal")
    result = NS(
        success=True,
        job_id=uid,
        backend_name="garnet",
        results=[exp],
        get_memory=lambda i: list(bits),
        get_counts=lambda i: {s: bits.count(s) for s in "01"},
    )
    job = NS(job_id=lambda: uid, result=lambda **kw: result)
    row = store.pending("b")
    exp.calibration_set_id = "other"
    with pytest.raises(ValueError):
        device.accept(row, job)
    exp.calibration_set_id = "cal"
    assert device.accept(row, job)["state"] == "review"
    assert store.status()["available_blocks"] == 0


def test_ai():
    h = [core.check(fixture(i)) for i in range(32)]
    assert core.anomaly(h[:31], h[0]) is None
    assert isinstance(core.anomaly(h, h[0]), float)


def test_iqm():
    from uuid import UUID

    from iqm.iqm_client import IQMClient
    from iqm.qiskit_iqm.iqm_provider import IQMBackend
    from iqm.station_control.interface.models import DynamicQuantumArchitecture

    qubits = ["QB" + str(i) for i in range(1, 21)]

    def gate(loci):
        return dict(
            default_implementation="test",
            implementations={"test": dict(loci=loci)},
            override_default_implementation={},
        )

    gates = {name: gate([(q,) for q in qubits]) for name in ("prx", "measure")}
    gates["cz"] = gate(list(zip(qubits, qubits[1:])))
    arch = DynamicQuantumArchitecture(
        calibration_set_id=UUID(int=1),
        qubits=qubits,
        computational_resonators=[],
        gates=gates,
    )

    class Fixture:
        quantum_computer_name = "offline"

        def get_dynamic_quantum_architecture(self, *args):
            return arch

        create_circuit_job_definition = IQMClient.create_circuit_job_definition

    backend = IQMBackend(Fixture())
    qc, cal = device.circuit(backend, "QB8")
    multi, _ = device.circuit(backend, ",".join(qubits))
    assert multi.num_clbits == 20 and multi.count_ops()["measure"] == 20
    assert cal == str(UUID(int=1)) and qc.num_clbits == 1


def test_api():
    client = TestClient(app)
    assert client.get("/v1/status").status_code == 401
    client.headers["Authorization"] = "Bearer " + "a" * 40
    assert client.post("/v1/seed").status_code == 503
    put()
    store.release("x", 256)
    assert "raw" not in client.get("/v1/batches").json()[0]
    r = client.post("/v1/seed")
    assert len(r.json()["hex"]) == 32 and r.headers["cache-control"] == "no-store"
    assert client.post("/v1/seed").status_code == 503


def test_mcp():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    put()
    store.release("x", 256)

    async def smoke():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "qalea.server"],
            env={"QALEA_DB": os.environ["QALEA_DB"]},
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            assert len((await client.list_tools()).tools) == 5
            assert not (await client.call_tool("qalea_consume_seed", {})).isError

    asyncio.run(smoke())
    with pytest.raises(store.Unavailable):
        store.take()


def test_parallel():
    from qalea.audit import process_audit

    put()
    assert process_audit(store.reports())["checked"] == 1


def test_ordered_iqm_result():
    from collections import Counter

    from iqm.qiskit_iqm.iqm_job import IQMJob
    from qiskit.result import Result

    uid = str(uuid.uuid4())
    cal = str(uuid.uuid4())
    bits = fixture()
    ordered = IQMJob._iqm_format_measurement_results(
        {"c_1_0_0": [[int(c)] for c in bits]}, 4096
    )
    result = Result.from_dict(
        dict(
            backend_name="garnet",
            backend_version="",
            qobj_id="",
            job_id=uid,
            success=True,
            results=[
                dict(
                    shots=4096,
                    success=True,
                    data=dict(counts=Counter(ordered), memory=ordered),
                    header={"name": "fixture"},
                    calibration_set_id=cal,
                )
            ],
        )
    )
    store.reserve("x", cal, "QB8")
    store.attach("x", uid)
    device.accept(
        store.pending("x"), NS(job_id=lambda: uid, result=lambda **kw: result)
    )
    with store.transaction() as db:
        assert db.execute("select raw from batches").fetchone()[0] == bits


def test_uint24_no_reuse():
    put()
    store.release("x", 256)
    with ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(lambda i: store.take24(), range(5)))
    assert sorted(r["offset"] for r in rows) == [0, 24, 48, 72, 96]
    assert all(0 <= r["value"] < 2**24 for r in rows)
    with pytest.raises(store.Unavailable):
        store.take()
    with pytest.raises(store.Unavailable):
        store.take24()


def test_conflicts():
    from qalea.parallel import placement, screen

    a, b = fixture(), fixture(9)
    report = screen("".join("".join(x) for x in zip(a, a, b)), ["QB1", "QB2", "QB3"])
    assert not report["passed"] and report["max_pair_abs_phi"] == 1
    chosen = placement(report)
    assert "QB3" in chosen and len(chosen) == 2


def test_joint_history():
    from qalea.experiment import measurements, recommend

    for i in range(3):
        store.reserve(str(i), "cal", "QB1,QB2")
        store.attach(str(i), str(i))
        raw = "".join("".join(x) for x in zip(fixture(i), fixture(10 + i)))
        store.record(str(i), str(i), raw)
    assert measurements("QB1,QB2", "cal", True, "QB2")[0][0] == fixture(10)
    with pytest.raises(ValueError):
        store.release("0", 256)
    assert len(recommend(store.reports())["parallel_suggestion"]) == 2


def test_lab_separation():
    from qalea.experiment import BASIC, evaluate, latest, measured, synthetic

    assert latest()["status"] == "no_measurement_experiment"
    with pytest.raises(ValueError):
        measured("QB8", "c", True, BASIC, "serial", "cpu")
    for i in range(4):
        put(str(i), fixture(i))
    with pytest.raises(ValueError):
        measured("QB8", "c", False, BASIC, "serial", "cpu")
    d = measured("QB8", "c", True, BASIC, "serial", "cpu")
    assert d == latest() and d["test_batches"] == 1 and d["models"][0]["n"] == 4080
    with pytest.raises(ValueError):
        store.release("0", 256)
    assert "repeat" in evaluate(synthetic("sticky"), BASIC, "serial")["signals"]
    assert not evaluate(synthetic("iid"), BASIC, "serial")["signals"]


def test_windows():
    from qalea.experiment import split
    from qalea.models import windows

    x, y = windows(["0" * 4096, "1" * 4096])
    assert (
        len(x) == 8160 and x[4079].sum() == 0 and y[4079] == 0 and x[4080].sum() == 16
    )
    with pytest.raises(ValueError):
        split([fixture()] * 3)


def test_recommendation():
    from qalea.experiment import recommend

    def row(q, passed):
        return dict(qubit=q, health=dict(passed=passed, ai_score=None), calibration="a")

    assert recommend([row("QB1", True)] * 3)["suggested_qubit"] is None
    assert (
        recommend([row("QB1", True), row("QB2", False)] * 3)["suggested_qubit"] == "QB1"
    )


def test_security_headers_and_host():
    client = TestClient(app)
    r = client.get("/v1/status")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    for name in (
        "x-content-type-options",
        "x-frame-options",
        "content-security-policy",
    ):
        assert name in r.headers
    assert r.headers["cache-control"] == "no-store"
    auth = {"Authorization": "Bearer " + "a" * 40}
    assert client.get("/v1/status", headers=auth).status_code == 200
    evil = {**auth, "Host": "attacker.example"}
    r = client.get("/v1/status", headers=evil)
    assert r.status_code == 400 and r.headers["x-frame-options"] == "DENY"


def test_short_key_rejected(monkeypatch):
    monkeypatch.setenv("QALEA_API_KEY", "short")
    client = TestClient(app)
    assert (
        client.get("/v1/status", headers={"Authorization": "Bearer short"}).status_code
        == 401
    )


def test_auth_lockout_and_rate_limit(monkeypatch):
    monkeypatch.setenv("QALEA_AUTH_FAILURES_PER_MINUTE", "3")
    client = TestClient(app)
    bad = {"Authorization": "Bearer " + "b" * 40}
    assert [client.get("/v1/status", headers=bad).status_code for _ in range(4)] == [
        401,
        401,
        401,
        429,
    ]
    good = {"Authorization": "Bearer " + "a" * 40}
    assert client.get("/v1/status", headers=good).status_code == 429
    from qalea import api

    api.failures.reset()
    monkeypatch.setenv("QALEA_REQUESTS_PER_MINUTE", "2")
    codes = [client.get("/v1/status", headers=good).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_ledger_permissions(tmp_path, monkeypatch):
    path = tmp_path / "loose.sqlite3"
    path.touch(mode=0o644)
    os.chmod(path, 0o644)
    monkeypatch.setenv("QALEA_DB", str(path))
    store.status()
    assert path.stat().st_mode & 0o777 == 0o600
    link = tmp_path / "link.sqlite3"
    link.symlink_to(path)
    monkeypatch.setenv("QALEA_DB", str(link))
    with pytest.raises(OSError):
        store.status()
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o777)
    monkeypatch.setenv("QALEA_DB", str(shared / "q.sqlite3"))
    with pytest.raises(PermissionError):
        store.status()


def test_api_launcher_refuses_remote(monkeypatch):
    from qalea import api

    assert (
        api.loopback("127.0.0.1")
        and api.loopback("[::1]")
        and api.loopback("localhost")
    )
    assert not api.loopback("0.0.0.0") and not api.loopback("example.com")
    monkeypatch.delenv("QALEA_ALLOW_REMOTE", raising=False)
    monkeypatch.setattr(sys, "argv", ["qalea-api", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        api.main()
    monkeypatch.setenv("QALEA_API_KEY", "short")
    monkeypatch.setattr(sys, "argv", ["qalea-api"])
    with pytest.raises(SystemExit):
        api.main()


def remote_client(monkeypatch, consume=False):
    from qalea import remote

    monkeypatch.setenv("QALEA_MCP_KEY", "m" * 40)
    remote.failures.reset()
    remote.requests.reset()
    return TestClient(remote.create_app(consume))


RPC = {"Accept": "application/json, text/event-stream"}


def rpc(client, method, params=None, key="m" * 40, **headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post(
        "/mcp",
        json=body,
        headers={**RPC, "Authorization": "Bearer " + key, **headers},
    )


def payload(r):
    import json

    return json.loads(r.json()["result"]["content"][0]["text"])


def test_remote_mcp_read_only(monkeypatch):
    put()
    store.release("x", 256)
    with remote_client(monkeypatch) as client:
        r = client.post("/mcp", json={}, headers=RPC)
        assert r.status_code == 401 and r.headers["x-frame-options"] == "DENY"
        assert rpc(client, "tools/list", key="z" * 40).status_code == 401
        assert rpc(client, "tools/list", host="evil.example").status_code == 400
        assert rpc(client, "tools/list", origin="https://evil.example").status_code in (
            400,
            403,
        )
        r = rpc(client, "tools/list")
        assert r.status_code == 200, r.text
        names = {t["name"] for t in r.json()["result"]["tools"]}
        assert names == {"qalea_status", "qalea_provenance", "qalea_latest_analysis"}
        r = rpc(client, "tools/call", {"name": "qalea_status", "arguments": {}})
        assert payload(r)["available_blocks"] == 1
        r = rpc(client, "tools/call", {"name": "qalea_consume_seed", "arguments": {}})
        assert r.json()["result"]["isError"]
    assert store.status()["available_blocks"] == 1


def test_remote_mcp_consume_opt_in(monkeypatch):
    put()
    store.release("x", 256)
    with remote_client(monkeypatch, consume=True) as client:
        tools = rpc(client, "tools/list").json()["result"]["tools"]
        spend = next(t for t in tools if t["name"] == "qalea_consume_seed")
        assert spend["annotations"]["destructiveHint"] is True
        r = rpc(client, "tools/call", {"name": "qalea_consume_seed", "arguments": {}})
        assert len(payload(r)["hex"]) == 32
    assert store.status()["available_blocks"] == 0


def test_remote_mcp_launcher_and_body_limit(monkeypatch):
    from qalea import remote

    monkeypatch.setattr(sys, "argv", ["qalea-mcp-remote", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        remote.main()
    monkeypatch.delenv("QALEA_MCP_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["qalea-mcp-remote"])
    with pytest.raises(SystemExit):
        remote.main()
    with remote_client(monkeypatch) as client:
        big = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "ping",
            "params": {"x": "a" * 70000},
        }
        r = client.post(
            "/mcp", json=big, headers={**RPC, "Authorization": "Bearer " + "m" * 40}
        )
        assert r.status_code == 413
