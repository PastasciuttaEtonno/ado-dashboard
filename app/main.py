import asyncio
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Path as PathParam, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .ado import AdoAuthError, AdoClient, AdoError
from .dashboard import Builder
from .demo import demo_transport
from .text import sections

ORG = os.environ.get("ADO_ORG", "").strip()
PAT = os.environ.get("ADO_PAT", "").strip()
TZ = ZoneInfo(os.environ.get("TZ") or "Europe/Rome")
DEMO = not ORG and not PAT
CACHE_SECONDS = 90  # meno dei 2 minuti con cui la pagina rilegge per le notifiche

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# Solo localhost: impedisce a un sito esterno di leggere la dashboard via DNS rebinding.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

_cache: dict[int, tuple[float, dict]] = {}
_lock = asyncio.Lock()


@app.middleware("http")
async def headers(request, call_next):
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    )
    r.headers["Cache-Control"] = "no-cache"
    return r


@asynccontextmanager
async def ado():
    http = (
        httpx.AsyncClient(transport=demo_transport())
        if DEMO else httpx.AsyncClient(auth=("", PAT), timeout=30)
    )
    async with http:
        yield AdoClient(http, "demo" if DEMO else ORG)


async def load(days):
    async with ado() as client:
        data = await Builder(client, days, datetime.now(TZ)).build()
    return {**data, "org": "demo" if DEMO else ORG, "demo": DEMO}


def not_configured():
    if not DEMO and not (ORG and PAT):
        name = "ADO_PAT" if ORG else "ADO_ORG"
        return JSONResponse({"error": f"Manca {name} nel file .env."}, 500)


def failure(e):
    return JSONResponse({"error": str(e)}, 401 if isinstance(e, AdoAuthError) else 502)


@app.get("/api/items/{id_}/text")
async def item_text(id_: int = PathParam(ge=1)):
    """Letto solo quando si apre una riga, così la pagina non si appesantisce."""
    if error := not_configured():
        return error
    try:
        async with ado() as client:
            return {"sections": sections(await client.work_item(id_))}
    except AdoError as e:
        return failure(e)


@app.get("/api/dashboard")
async def dashboard(days: Literal["14", "30", "90"] = "14", refresh: bool = Query(False)):
    if error := not_configured():
        return error
    n = int(days)
    async with _lock:
        hit = _cache.get(n)
        if hit and not refresh and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        try:
            data = await load(n)
        except AdoError as e:
            return failure(e)
        if refresh:
            _cache.clear()
        _cache[n] = (time.monotonic(), data)
        return data


@app.get("/healthz")
async def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
