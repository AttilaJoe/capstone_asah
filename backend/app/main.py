import logging

from fastapi import FastAPI, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import ai, auth, inventory, master, misc, transactions
from app.core.config import settings
from app.core.database import check_database
from app.core.responses import error, success

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Backend API UD Untung Lestari. Semua endpoint bisnis berada di /api/v1.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException):
    # Pastikan envelope error berada di level teratas, sesuai kontrak FE.
    if isinstance(exc.detail, dict) and exc.detail.get("success") is False:
        payload = exc.detail
    else:
        payload = error(str(exc.detail), "HTTP_ERROR", None)
    return JSONResponse(status_code=exc.status_code, content=payload, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError):
    details = []
    for item in exc.errors():
        location = [str(part) for part in item.get("loc", []) if part != "body"]
        details.append({"field": ".".join(location), "message": item.get("msg", "Nilai tidak valid")})
    return JSONResponse(
        status_code=422,
        content=error("Data tidak valid", "VALIDATION_ERROR", details),
    )


@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(request: Request, exc: SQLAlchemyError):
    # Detail lengkap hanya dicatat di log server; jangan kirim SQL/kredensial ke klien.
    logger.exception(
        "Database error while handling %s %s",
        request.method,
        request.url.path,
    )
    return JSONResponse(
        status_code=500,
        content=error("Terjadi kesalahan pada database.", "DATABASE_ERROR", None),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception(
        "Unhandled server error while handling %s %s",
        request.method,
        request.url.path,
    )
    return JSONResponse(
        status_code=500,
        content=error("Terjadi kesalahan pada server.", "INTERNAL_SERVER_ERROR", None),
    )


@app.get("/")
def root():
    return success("UD Untung Lestari API aktif", {"version": "0.1.0", "docs": "/docs"})


@app.get("/health")
def health():
    try:
        check_database()
        return success("API dan database tersedia", {"status": "ok", "database": "connected"})
    except Exception:
        return JSONResponse(
            status_code=503,
            content=error("Database tidak dapat dihubungi.", "DATABASE_UNAVAILABLE", None),
        )


app.include_router(auth.router, prefix="/api/v1")
app.include_router(master.router, prefix="/api/v1")
app.include_router(transactions.router, prefix="/api/v1")
app.include_router(inventory.router, prefix="/api/v1")
app.include_router(misc.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
