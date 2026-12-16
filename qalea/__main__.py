import argparse
import json
import sys

from . import device, store


def main():
    p = argparse.ArgumentParser(description="QALEA research only")
    commands = p.add_subparsers(dest="action", required=True)
    for op in ["plan", "collect"]:
        commands.add_parser(op).add_argument("--qubit", default="QB8")
    commands.add_parser("resume").add_argument("batch")
    release = commands.add_parser("release")
    release.add_argument("batch")
    release.add_argument("--assumed-min-entropy", type=int, required=True)
    for op in ["status", "batches"]:
        commands.add_parser(op)
    a = p.parse_args()
    try:
        if a.action in ["plan", "collect"]:
            result = device.run(a.qubit, a.action == "collect")
        elif a.action == "resume":
            result = device.resume(a.batch)
        elif a.action == "release":
            result = {"released_blocks": store.release(a.batch, a.assumed_min_entropy)}
        elif a.action == "status":
            result = store.status()
        else:
            result = store.reports()
        print(json.dumps(result, indent=2))
    except Exception as exc:
        print(
            "Stopped:",
            type(exc).__name__,
            "Check batches and IQM before any new submission.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
