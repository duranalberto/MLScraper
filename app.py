import logging
import os
from argparse import ArgumentParser
from asyncio import create_task as asyncio_create_task
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from uvicorn import run as uvicorn_run

from scraper.api.routers import articles as articles_router
from scraper.api.routers import deals as deals_router
from scraper.api.routers import jobs as jobs_router
from scraper.api.routers import stores as stores_router
from scraper.jobs.loader import DEFAULT_CONFIG_PATH
from scraper.runtime.orchestrator import Scrapper
from scraper.runtime.telegram_notifications import TelegramNotifier
from scraper.runtime.url_preview import preview_job_url, supported_preview_providers
from utils.spa_static import SPAStaticFiles

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000

scrapper: Scrapper | None = None
_FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


def get_server_host() -> str:
    """Return the bind host configured via ``HOST`` (defaults to ``0.0.0.0``)."""
    return os.getenv("HOST", DEFAULT_HOST).strip() or DEFAULT_HOST


def get_server_port() -> int:
    """Return the listen port configured via ``PORT`` (defaults to ``8000``).

    Raises:
        ValueError: If ``PORT`` is set to a non-integer or outside ``1..65535``.
    """
    raw_port = os.getenv("PORT")
    if raw_port is None or not raw_port.strip():
        return DEFAULT_PORT
    try:
        port = int(raw_port.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid PORT value {raw_port!r}: must be an integer.") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"Invalid PORT value {port}: must be between 1 and 65535.")
    return port


def format_public_url(host: str, port: int) -> str:
    """Build a clickable local URL from a bind ``host`` and ``port``."""
    display_host = "localhost" if host in {"0.0.0.0", "::", ""} else host
    if port == 80:
        return f"http://{display_host}"
    return f"http://{display_host}:{port}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scrapper
    scrapper = Scrapper(notifier=TelegramNotifier(logger))
    scraping_task = asyncio_create_task(scrapper.run())
    logger.info("Scrapper background task started.")
    base_url = format_public_url(get_server_host(), get_server_port())
    if _FRONTEND_DIST.is_dir():
        logger.info("MLScraper web UI available at %s (health: %s/health)", base_url, base_url)
    else:
        logger.info(
            "MLScraper API available at %s (health: %s/health; SPA not built at %s)",
            base_url,
            base_url,
            _FRONTEND_DIST,
        )
    yield
    scraping_task.cancel()
    logger.info("Lifespan shutdown: Scrapper task cancelled.")


app = FastAPI(lifespan=lifespan)
app.include_router(stores_router.router)
app.include_router(jobs_router.router)
app.include_router(articles_router.router)
app.include_router(deals_router.router)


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
        uvicorn_run(app, host=get_server_host(), port=get_server_port())
