import os

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import store

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
SPEND = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False
)


def qalea_status() -> dict:
    """Report remaining research blocks. Never submits QPU jobs."""
    return store.status()


def qalea_provenance() -> list[dict]:
    """List recent measurement metadata and diagnostic statistics."""
    return store.reports()


def qalea_latest_analysis() -> dict:
    """Read the last completed ledger experiment. No raw bits."""
    from .experiment import latest

    return latest()


def qalea_consume_seed() -> dict:
    """Spend one 128-bit research block. Not for secrets. Empty means unavailable."""
    try:
        return store.take()
    except store.Unavailable:
        return {"error": "empty"}


def qalea_consume_uint24() -> dict:
    """Spend 24 extracted bits for a research integer. No IQM request."""
    try:
        return store.take24()
    except store.Unavailable:
        return {"error": "empty"}


def register(server, consume=True):
    """Attach read-only tools, and the one-time consuming tools when allowed."""
    for fn in (qalea_status, qalea_provenance, qalea_latest_analysis):
        server.tool(annotations=READ)(fn)
    if consume:
        for fn in (qalea_consume_seed, qalea_consume_uint24):
            server.tool(annotations=SPEND)(fn)
    return server


mcp = register(FastMCP("QALEA Research"))


def main():
    # stdio tools never need provider or HTTP credentials.
    for name in ("IQM_TOKEN", "QALEA_API_KEY", "QALEA_MCP_KEY"):
        os.environ.pop(name, None)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
