"""Shared HTTP guards for the REST API and the remote MCP endpoint."""

import ipaddress
import os
import threading
import time
from collections import deque

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
}
DEFAULT_HOSTS = "127.0.0.1,localhost,[::1]"
WINDOW = 60.0


class Limiter:
    """Per-client sliding window kept in memory. Single-process deployments only."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events = {}

    def hit(self, client, limit):
        now = time.monotonic()
        with self.lock:
            if len(self.events) > 4096:
                self.events = {
                    k: v for k, v in self.events.items() if v and now - v[-1] < WINDOW
                }
            q = self.events.setdefault(client, deque())
            while q and now - q[0] >= WINDOW:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def blocked(self, client, limit):
        now = time.monotonic()
        with self.lock:
            q = self.events.get(client, ())
            return sum(now - t < WINDOW for t in q) >= limit

    def reset(self):
        with self.lock:
            self.events.clear()


def limit(name, default):
    try:
        value = int(os.getenv(name, default))
    except ValueError:
        value = default
    return max(1, value)


def client_id(request):
    return request.client.host if request.client else "unknown"


def allowed_hosts():
    return {
        h.strip().lower()
        for h in os.getenv("QALEA_ALLOWED_HOSTS", DEFAULT_HOSTS).split(",")
        if h.strip()
    }


def host_of(request):
    host = request.headers.get("host", "").strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1] if "]" in host else ""
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_bind(parser, host, key_name):
    if not loopback(host) and os.getenv("QALEA_ALLOW_REMOTE") != "1":
        parser.error("non-loopback bind refused; use a TLS reverse proxy on loopback")
    if len(os.getenv(key_name, "")) < 32:
        parser.error(f"set {key_name} to at least 32 random characters")


def serve(app, host, port):
    import uvicorn

    uvicorn.run(
        app,
        host=host,
        port=port,
        server_header=False,
        date_header=False,
        proxy_headers=False,
        access_log=False,
        workers=1,
    )
