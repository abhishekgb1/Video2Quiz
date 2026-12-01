from contextlib import asynccontextmanager
import asyncio
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from backend.api.videos import cleanup_expired_sessions, router as videos_router
from backend.database.database import engine  # noqa: F401; retained for app/test integrations
from backend.services.video_service import recover_interrupted_jobs

@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(recover_interrupted_jobs)

    async def cleanup_loop():
        while True:
            await asyncio.to_thread(cleanup_expired_sessions)
            await asyncio.sleep(60)

    cleanup_task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass

app = FastAPI(title="Video2Quiz API", description="Turn educational videos into timestamped practice quizzes.",
              version="0.5.0", lifespan=lifespan)


@app.middleware("http")
async def temporary_response_headers(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response
app.add_middleware(CORSMiddleware, allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if origin.strip()],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(videos_router, prefix="/api")

@app.get("/health/ready")
def readiness():
    from sqlalchemy import text
    from fastapi import HTTPException
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "Database is temporarily unavailable.")
    return {"status": "ready", "database": "connected"}

@app.get("/", tags=["Health"])
def root():
    frontend_index = Path(os.getenv("FRONTEND_DIST_DIR", "frontend/dist")) / "index.html"
    if frontend_index.is_file():
        return FileResponse(frontend_index)
    return {"message": "Video2Quiz API is running", "status": "healthy", "version": "0.5.0"}


frontend_dist = Path(os.getenv("FRONTEND_DIST_DIR", "frontend/dist"))
if frontend_dist.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
