"""Processo independente do agendador: python -m app.scheduler.worker"""
import logging
import signal
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler

from app.config import get_settings
from app.database.connection import get_session_factory
from app.integrations.tiktok.client import TikTokClient
from app.scheduler.tasks import run_cycle
from app.services.publishing_service import PublishingService
from app.services.settings_service import beat
from app.services.storage_service import get_storage
from app.services.tiktok_service import TikTokService
from app.utils.logging import configure_logging

logger = logging.getLogger(__name__)


def build_service() -> PublishingService:
    sessions = get_session_factory()

    def heartbeat() -> None:
        with sessions() as db:
            beat(db)

    return PublishingService(sessions, get_storage(), TikTokService(sessions, TikTokClient()), heartbeat)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(run_cycle, "interval", args=[build_service()], seconds=settings.scheduler_interval_seconds,
                      max_instances=1, coalesce=True, misfire_grace_time=None, next_run_time=datetime.now(timezone.utc))
    # Termina o ciclo atual antes de sair.
    signal.signal(signal.SIGTERM, lambda *_: scheduler.shutdown(wait=False))
    logger.info("Agendador iniciado", extra={"interval": settings.scheduler_interval_seconds})
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    logger.info("Agendador encerrado")


if __name__ == "__main__":
    main()
