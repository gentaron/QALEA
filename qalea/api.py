import ipaddress
import os
import secrets
import threading
import time
from collections import deque

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from . import store

# The API never talks to IQM; keep the provider token out of this process.
os.environ.pop("IQM_TOKEN", None)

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


failures = Limiter()
requests = Limiter()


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


def authorize(request: Request, authorization: str = Header(default="")):
    key = os.getenv("QALEA_API_KEY", "")
    who = client_id(request)
    if failures.blocked(who, limit("QALEA_AUTH_FAILURES_PER_MINUTE", 10)):
        raise HTTPException(429, "too many failed attempts")
    if len(key) < 32 or not secrets.compare_digest(
        authorization.encode(), ("Bearer " + key).encode()
    ):
        failures.hit(who, 10**9)
        raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
    if not requests.hit(who, limit("QALEA_REQUESTS_PER_MINUTE", 120)):
        raise HTTPException(429, "rate limited")


app = FastAPI(
    title="QALEA Research",
    dependencies=[Depends(authorize)],
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def harden(request, call_next):
    if host_of(request) not in allowed_hosts():
        # Blocks DNS rebinding and accidental exposure under an unexpected name.
        response = JSONResponse({"detail": "invalid host"}, status_code=400)
    else:
        response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


app.get("/v1/status")(store.status)
app.get("/v1/batches")(store.reports)


@app.post("/v1/seed")
def seed():
    try:
        return store.take()
    except store.Unavailable:
        raise HTTPException(503, "no released blocks") from None


@app.post("/v1/uint24")
def uint24():
    try:
        return store.take24()
    except store.Unavailable:
        raise HTTPException(503, "no released blocks") from None


@app.get("/v1/analysis")
def analysis():
    from .experiment import latest

    return latest()


def loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def main():
    """Serve on loopback with hardened defaults. Remote binding needs explicit opt-in."""
    import argparse

    import uvicorn

    p = argparse.ArgumentParser(description="QALEA research API (loopback only)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    if not loopback(a.host) and os.getenv("QALEA_ALLOW_REMOTE") != "1":
        p.error("non-loopback bind refused; use a TLS reverse proxy on loopback")
    if len(os.getenv("QALEA_API_KEY", "")) < 32:
        p.error("set QALEA_API_KEY to at least 32 random characters")
    uvicorn.run(
        app,
        host=a.host,
        port=a.port,
        server_header=False,
        date_header=False,
        proxy_headers=False,
        access_log=False,
        workers=1,
    )


if __name__ == "__main__":
    main()
