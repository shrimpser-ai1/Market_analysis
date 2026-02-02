"""Market Analysis — entry point (API + scheduler)."""

import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from market_analysis.api import router
from market_analysis.config import MA_LOG_LEVEL, MA_PORT
from market_analysis.core.database import get_engine
from market_analysis.scheduler import create_scheduler

logging.basicConfig(
    level=getattr(logging, MA_LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler

    # Ensure DB tables exist
    get_engine()
    logger.info("Database initialised")

    # Start scheduler
    _scheduler = create_scheduler()
    _scheduler.start()
    logger.info("Scheduler started (%d jobs)", len(_scheduler.get_jobs()))

    yield

    # Shutdown
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")


app = FastAPI(
    title="Market Analysis",
    description="OHLCV collection & technical indicators",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(router)


if __name__ == "__main__":
    uvicorn.run(
        "market_analysis.main:app",
        host="0.0.0.0",
        port=MA_PORT,
        log_level=MA_LOG_LEVEL.lower(),
    )
