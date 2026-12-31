import asyncio
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .ado import AdoAuthError, AdoClient, AdoError
from .dashboard import Builder
from .demo import demo_transport

ORG = os.environ.get("ADO_ORG", "").strip()
PAT = os.environ.get("ADO_PAT", "").strip()
TZ = ZoneInfo(os.environ.get("TZ") or "Europe/Rome")
DEMO = not ORG and not PAT
CACHE_SECONDS = 120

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


async def load(days):
    http = (
        httpx.AsyncClient(transport=demo_transport())
        if DEMO else httpx.AsyncClient(auth=("", PAT), timeout=30)
    )
    async with http:
        client = AdoClient(http, "demo" if DEMO else ORG)
        data = await Builder(client, days, datetime.now(TZ)).build()
    return {**data, "org": "demo" if DEMO else ORG, "demo": DEMO}


@app.get("/api/dashboard")
async def dashboard(days: Literal["14", "30", "90"] = "14", refresh: bool = Query(False)):
    if not DEMO and not (ORG and PAT):
        name = "ADO_PAT" if ORG else "ADO_ORG"
        return JSONResponse({"error": f"Manca {name} nel file .env."}, 500)
    n = int(days)
    async with _lock:
        hit = _cache.get(n)
        if hit and not refresh and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        try:
            data = await load(n)
        except AdoError as e:
            return JSONResponse({"error": str(e)}, 401 if isinstance(e, AdoAuthError) else 502)
        if refresh:
            _cache.clear()
        _cache[n] = (time.monotonic(), data)
        return data


@app.get("/healthz")
async def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
