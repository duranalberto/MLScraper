import logging
from argparse import ArgumentParser
from asyncio import create_task as asyncio_create_task
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from uvicorn import run as uvicorn_run

from scraper.api.routers import articles as articles_router
from scraper.api.routers import jobs as jobs_router
from scraper.api.routers import stores as stores_router
from scraper.jobs.loader import DEFAULT_CONFIG_PATH
from scraper.runtime.orchestrator import Scrapper
from scraper.runtime.telegram_notifications import TelegramNotifier
from scraper.runtime.url_preview import preview_job_url, supported_preview_providers
from utils.spa_static import SPAStaticFiles

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


scrapper: Scrapper | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scrapper
    scrapper = Scrapper(notifier=TelegramNotifier(logger))
    scraping_task = asyncio_create_task(scrapper.run())
    logger.info("Scrapper background task started.")
    yield
    scraping_task.cancel()
    logger.info("Lifespan shutdown: Scrapper task cancelled.")


app = FastAPI(lifespan=lifespan)
app.include_router(stores_router.router)
app.include_router(jobs_router.router)
app.include_router(articles_router.router)


@app.get("/health")
async def health():
    """
    Liveness + readiness probe.
    Returns 200 once the scraper is running.
    Returns 503 while still in 'starting' state so orchestrators can gate traffic.
    """
    if scrapper is None or scrapper.health["status"] == "starting":
        raise HTTPException(status_code=503, detail="Scraper not yet initialised.")
    return scrapper.health


# Serve the built frontend SPA (see https://fastapi.tiangolo.com/tutorial/frontend/).
# Mounted last so explicit routes above (``/health``, the ``/api/...`` routers)
# are matched first; Starlette checks routes/mounts in registration order.
_FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", SPAStaticFiles(directory=_FRONTEND_DIST, html=True), name="spa")
else:
    logger.warning(
        "Frontend build not found at %s; running API-only (run `npm run build` "
        "in frontend/ to serve the SPA).",
        _FRONTEND_DIST,
    )


def _build_parser() -> ArgumentParser:
    parser = ArgumentParser(description="MLScraper service and utilities.")
    subparsers = parser.add_subparsers(dest="command")

    preview = subparsers.add_parser(
        "preview-url",
        help="Generate one job URL from config/jobs.yaml without running the scraper.",
    )
    preview.add_argument(
        "--provider",
        required=True,
        choices=supported_preview_providers(),
    )
    preview.add_argument("--job-id", required=True)
    preview.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    return parser


if __name__ == "__main__":
    parser = _build_parser()
    args = parser.parse_args()
    if args.command == "preview-url":
        print(
            preview_job_url(
                job_id=args.job_id,
                provider=args.provider,
                config_path=Path(args.config),
            )
        )
    else:
        uvicorn_run(app, host="0.0.0.0", port=80)
