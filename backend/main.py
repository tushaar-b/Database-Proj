"""IntelliVest Application Gateway (FastAPI Entrypoint)."""
from contextlib import asynccontextmanager, closing
import ipaddress
import logging

import psycopg2
from fastapi import FastAPI, HTTPException
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import settings
from backend.database import close_pools
from backend.routers import alerts, auth, cashflow, intelligence, market, portfolios, recommendations, rebalance, users

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    close_pools()

app = FastAPI(
    title="IntelliVest API Gateway",
    description="Database-centric closed-loop financial platform API connecting personal cashflow and PostgreSQL risk analytics.",
    version="0.1.0",
    lifespan=lifespan,
    redirect_slashes=not settings.RENDER_FREE_EDGE,
)


async def local_only(request, call_next):
    """Reject remote clients outside the explicitly configured production mode."""
    client = request.client.host if request.client else ""
    try:
        is_local = ipaddress.ip_address(client).is_loopback
    except ValueError:
        is_local = False
    if not is_local:
        return JSONResponse(status_code=403, content={"detail": "IntelliVest is local-only and restricted to local clients"})
    return await call_next(request)


if not settings.is_production:
    app.middleware("http")(local_only)

app.include_router(auth.router)
app.include_router(market.router)
app.include_router(intelligence.router)
app.include_router(users.router)
app.include_router(cashflow.router)
app.include_router(recommendations.router)
app.include_router(portfolios.router)
app.include_router(alerts.router)
app.include_router(rebalance.router)


@app.exception_handler(psycopg2.Error)
async def database_error_handler(_request, exc: psycopg2.Error):
    logger.error("PostgreSQL request failed type=%s sqlstate=%s", type(exc).__name__, exc.pgcode)
    return JSONResponse(status_code=503, content={"detail": "Database operation failed; retry after checking database connectivity"})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    if not settings.is_production:
        return await request_validation_exception_handler(request, exc)
    errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins or ["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Health"])
def root():
    return {
        "app": "IntelliVest API Gateway",
        "status": "online",
        "version": "0.1.0",
        "env": settings.APP_ENV,
    }


@app.get("/health", tags=["Health"])
def health_check():
    checks = {}
    for name, url in (("advisory_db", settings.ADVISORY_DB_URL), ("risk_db", settings.RISK_DB_URL)):
        try:
            with closing(psycopg2.connect(url, connect_timeout=3)) as conn, conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            checks[name] = "connected"
        except Exception as exc:
            checks[name] = "unavailable" if settings.is_production else f"unavailable: {type(exc).__name__}"
    healthy = all(value == "connected" for value in checks.values())
    if not healthy:
        raise HTTPException(status_code=503, detail={"status": "unhealthy", **checks})
    return {"status": "healthy", **checks}
