from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import AsyncSessionLocal, Base, engine, run_sync_migrations
from app.routers import exports, settings, studies
from app.routers.settings import ensure_default_settings
from app.seed import ensure_demo_seed

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(run_sync_migrations)
    async with AsyncSessionLocal() as session:
        await ensure_default_settings(session)
        await ensure_demo_seed(session)
    yield


app = FastAPI(
    title="R&D Workbench MVP",
    description="Локальное веб-приложение для R&D-исследований, НИОКР по ГОСТ/РК, Trade Study и ТЭО",
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(settings.router)
app.include_router(studies.router)
app.include_router(exports.router)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
