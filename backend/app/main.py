"""FastAPI application: REST routers + /ws endpoint, with the Redis->WS subscriber in the lifespan."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .redis_client import redis_client
from .routers import agents, audit, auth, commits, github_oauth, google_oauth, projects, threads
from .ws import endpoint as ws_endpoint
from .ws.subscriber import run_subscriber

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = asyncio.Event()
    sub_task = asyncio.create_task(run_subscriber(stop))
    log.info("startup complete")
    try:
        yield
    finally:
        stop.set()
        sub_task.cancel()
        try:
            await sub_task
        except asyncio.CancelledError:
            pass
        await redis_client.aclose()
        log.info("shutdown complete")


app = FastAPI(title="Multi-Agent AI Platform", version="0.3.0", lifespan=lifespan)

# Auth is a bearer token (not cookies), so a wildcard dev origin is safe: with allow_origins=["*"]
# the spec requires allow_credentials=False. Set CORS_ORIGINS to explicit origins for production.
_origins = settings.cors_list
_allow_all = "*" in _origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _allow_all else _origins,
    allow_credentials=not _allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(github_oauth.router)
app.include_router(google_oauth.router)
app.include_router(projects.router)
app.include_router(threads.router)
app.include_router(agents.router)
app.include_router(commits.router)
app.include_router(audit.router)
app.include_router(ws_endpoint.router)


@app.get("/health", tags=["meta"])
async def health() -> dict:
    return {"status": "ok", "service": "multi-agent-platform", "step": 2}
