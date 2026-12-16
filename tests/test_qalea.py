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
    monkeypatch.delenv("IQM_TOKEN", raising=False)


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
            assert len((await client.list_tools()).tools) == 3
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
