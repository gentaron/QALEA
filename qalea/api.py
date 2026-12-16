import os
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from . import store
from .security import (
    SECURITY_HEADERS,
    Limiter,
    allowed_hosts,
    check_bind,
    client_id,
    host_of,
    limit,
    loopback,  # noqa: F401 - re-exported for callers and tests
    serve,
)

# The API never talks to IQM; keep the provider token out of this process.
os.environ.pop("IQM_TOKEN", None)

failures = Limiter()
requests = Limiter()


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


def main():
    """Serve on loopback with hardened defaults. Remote binding needs explicit opt-in."""
    import argparse

    p = argparse.ArgumentParser(description="QALEA research API (loopback only)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    check_bind(p, a.host, "QALEA_API_KEY")
    serve(app, a.host, a.port)


if __name__ == "__main__":
    main()
