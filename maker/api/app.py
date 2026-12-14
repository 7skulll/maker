"""FastAPI application factory with error mapping, static Web UI, and optional in-process worker."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from maker.adapters.providers import ProviderManager
from maker.api.routes import router
from maker.assets.service import AssetService, ProjectService
from maker.config import Settings
from maker.contracts.errors import MakerError
from maker.db import Database
from maker.jobs.service import JobService
from maker.jobs.worker import MakerWorker
from maker.profiles.service import ProfileService

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(
    settings: Settings | None = None,
    *,
    start_background_worker: bool = False,
    provider_manager: ProviderManager | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    cfg.ensure_dirs()

    db = Database(cfg.db_path)
    projects = ProjectService(db, cfg)
    assets = AssetService(db, cfg)
    profiles = ProfileService(db, cfg)
    providers = provider_manager or ProviderManager(cfg)
    jobs = JobService(db, cfg, assets, providers=providers)
    worker = MakerWorker(db, cfg, assets, providers=providers, profiles=profiles)

    stop_event = threading.Event()
    worker_thread: threading.Thread | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal worker_thread
        if start_background_worker:
            worker_thread = threading.Thread(
                target=worker.run_forever,
                args=(stop_event,),
                daemon=True,
                name="maker-worker",
            )
            worker_thread.start()
        try:
            yield
        finally:
            stop_event.set()
            if worker_thread and worker_thread.is_alive():
                worker_thread.join(timeout=3.0)

    app = FastAPI(title="Maker Media Production API", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.db = db
    app.state.projects = projects
    app.state.assets = assets
    app.state.profiles = profiles
    app.state.providers = providers
    app.state.jobs = jobs
    app.state.worker = worker

    @app.exception_handler(MakerError)
    async def handle_maker_error(_request: Request, exc: MakerError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.to_dict()})

    app.include_router(router)

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(str(WEB_DIR / "index.html"))

    return app


def run_cli() -> None:
    cfg = Settings()
    app = create_app(cfg, start_background_worker=cfg.enable_embedded_worker)
    uvicorn.run(app, host=cfg.host, port=cfg.port)
