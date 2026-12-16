import os

from mcp.server.fastmcp import FastMCP

from . import store

mcp = FastMCP("QALEA Research")


@mcp.tool()
def qalea_status() -> dict:
    """Report remaining research blocks. Never submits QPU jobs."""
    return store.status()


@mcp.tool()
def qalea_provenance() -> list[dict]:
    """List recent measurement metadata and diagnostic statistics."""
    return store.reports()


@mcp.tool()
def qalea_consume_seed() -> dict:
    """Spend one 128-bit research block. Not for secrets. Empty means unavailable."""
    try:
        return store.take()
    except store.Unavailable:
        return {"error": "empty"}


@mcp.tool()
def qalea_consume_uint24() -> dict:
    """Spend 24 extracted bits for a research integer. No IQM request."""
    try:
        return store.take24()
    except store.Unavailable:
        return {"error": "empty"}


@mcp.tool()
def qalea_latest_analysis() -> dict:
    """Read the last completed ledger experiment. No raw bits."""
    from .experiment import latest

    return latest()


def main():
    # stdio tools never need provider or HTTP credentials.
    for name in ("IQM_TOKEN", "QALEA_API_KEY"):
        os.environ.pop(name, None)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
