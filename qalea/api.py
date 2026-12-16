import os
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException

from . import store


def authorize(authorization: str = Header(default="")):
    key = os.getenv("QALEA_API_KEY", "")
    if len(key) < 32 or not secrets.compare_digest(
        authorization.encode(), ("Bearer " + key).encode()
    ):
        raise HTTPException(401, "unauthorized")


app = FastAPI(
    title="QALEA Research",
    dependencies=[Depends(authorize)],
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def nocache(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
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
