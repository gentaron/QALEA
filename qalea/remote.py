"""Remote MCP (Streamable HTTP) for OpenAI and Anthropic connectors.

Both providers call this endpoint from their own servers with
``Authorization: Bearer <QALEA_MCP_KEY>``. Serve it on loopback behind a TLS
reverse proxy and list the public hostname in ``QALEA_ALLOWED_HOSTS``.
Tools are read-only unless ``QALEA_MCP_ALLOW_CONSUME=1``.
"""

import os
import secrets

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from .security import (
    SECURITY_HEADERS,
    Limiter,
    allowed_hosts,
    check_bind,
    client_id,
    host_of,
    limit,
    serve,
)
from .server import register

PATH = "/mcp"
MAX_BODY = 64 * 1024

failures = Limiter()
requests = Limiter()


def consume_enabled():
    return os.getenv("QALEA_MCP_ALLOW_CONSUME") == "1"


def denial(request):
    """Return an error response, or None when the request may reach MCP."""
    if host_of(request) not in allowed_hosts():
        return JSONResponse({"error": "invalid host"}, status_code=400)
    who = client_id(request)
    if failures.blocked(who, limit("QALEA_AUTH_FAILURES_PER_MINUTE", 10)):
        return JSONResponse({"error": "too many failed attempts"}, status_code=429)
    key = os.getenv("QALEA_MCP_KEY", "")
    given = request.headers.get("authorization", "")
    if len(key) < 32 or not secrets.compare_digest(
        given.encode(), ("Bearer " + key).encode()
    ):
        failures.hit(who, 10**9)
        return JSONResponse(
            {"error": "unauthorized"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not requests.hit(who, limit("QALEA_MCP_REQUESTS_PER_MINUTE", 120)):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    return None


class Guard:
    """ASGI wrapper: host allowlist, bearer auth, rate limit, response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def harden(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(SECURITY_HEADERS)
            await send(message)

        refused = denial(Request(scope))
        if refused is not None:
            return await refused(scope, receive, harden)
        await self.app(scope, receive, harden)


def build(consume=None):
    hosts = sorted(allowed_hosts())
    server = FastMCP(
        "QALEA Research",
        instructions=(
            "Research-only ledger of IQM measurement batches. Values are not for "
            "secrets, keys, gambling or assets. Consuming tools spend a block once."
        ),
        stateless_http=True,
        json_response=True,
        streamable_http_path=PATH,
        max_request_body_size=MAX_BODY,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts + [h + ":*" for h in hosts],
            allowed_origins=[],  # server-to-server only; browsers are refused
        ),
    )
    register(server, consume_enabled() if consume is None else consume)
    return server


def create_app(consume=None):
    return Guard(build(consume).streamable_http_app())


def main():
    import argparse

    p = argparse.ArgumentParser(description="QALEA remote MCP (loopback only)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    a = p.parse_args()
    for name in ("IQM_TOKEN", "QALEA_API_KEY"):
        os.environ.pop(name, None)
    check_bind(p, a.host, "QALEA_MCP_KEY")
    serve(create_app(), a.host, a.port)


if __name__ == "__main__":
    main()
