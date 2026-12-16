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


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
