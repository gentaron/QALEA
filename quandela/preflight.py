"""Private cloud only. Install perceval-quandela~=1.3.0 and set QUANDELA_TOKEN.
Run python quandela/preflight.py. No job submission or measurement storage.
"""
import os
from math import pi


def configure(p, optics):
    # One control photon and one target photon in separate dual rails.
    p.add(0, optics.BS.H())
    p.add(2, optics.BS.H())
    for mode in (0, 1):
        p.add(mode, optics.Detector.threshold())
    phase = optics.FFConfigurator(
        2, offset=1, controlled_circuit=optics.PS(optics.P("phi")),
        default_config={"phi": 0},
    )
    phase.add_configuration([1, 0], {"phi": pi})
    p.add(0, phase)
    p.add(2, optics.BS.H())
    p.with_input(optics.BasicState([1, 0, 1, 0]))
    return p


def preflight():
    token = os.environ.get("QUANDELA_TOKEN")
    if not token or not token.strip():
        raise SystemExit("Missing QUANDELA_TOKEN")
    import perceval as pcvl

    try:
        remote = pcvl.RemoteProcessor("qpu:belenos", token=token, m=4)
        commands = remote.available_commands
    except Exception:
        raise SystemExit("Belenos metadata unavailable") from None
    print("Belenos metadata retrieved")
    if "samples" not in commands:
        raise SystemExit("Native samples unavailable")
    try:
        configure(remote, pcvl)
    except Exception as exc:
        raise SystemExit("Circuit construction failed: " + type(exc).__name__) from None
    print("Client circuit built. Hardware feed-forward and free quota unverified.")


if __name__ == "__main__":
    preflight()
