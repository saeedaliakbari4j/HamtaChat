from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.backend.api import admin, arena, auth, chat, conversations, extras, quota, rag
from app.backend.config import get_settings
from app.backend.database import get_session_factory, init_db
from app.backend.logging_metrics import configure_logging, metrics_response
from app.backend.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.backend.seed import seed_initial_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    await init_db()
    factory = get_session_factory()
    async with factory() as db:
        await seed_initial_data(db)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
    )

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware)

    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(conversations.router)
    app.include_router(rag.router)
    app.include_router(arena.router)
    app.include_router(quota.router)
    app.include_router(extras.router)
    app.include_router(admin.router)

    @app.get("/health", tags=["observability"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "app": settings.APP_NAME, "version": settings.APP_VERSION}

    @app.get("/metrics", tags=["observability"])
    async def metrics():
        return metrics_response()

    static_dir = settings.static_dir
    assets_dir = static_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        if static_dir.exists():
            if full_path:
                candidate = (static_dir / full_path).resolve()
                try:
                    candidate.relative_to(static_dir.resolve())
                except ValueError as exc:
                    raise HTTPException(status_code=403, detail="Forbidden") from exc
                if candidate.is_file():
                    return FileResponse(str(candidate))
            index_file = static_dir / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
        return JSONResponse(
            {"app": settings.APP_NAME, "status": "api-ready", "frontend": "not built yet"}
        )

    return app


app = create_app()
