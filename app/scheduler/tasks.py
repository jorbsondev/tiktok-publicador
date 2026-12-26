"""Um ciclo do agendador."""
import logging
import time

from sqlalchemy.exc import SQLAlchemyError

from app.scheduler.recovery import recover_interrupted
from app.services.publishing_service import PublishingService
from app.services.settings_service import beat
from app.services.storage_service import LocalStorage, S3Storage

logger = logging.getLogger(__name__)
MAX_PER_CYCLE = 20


def cleanup_temp(storage: LocalStorage | S3Storage, max_age: float = 24 * 3600) -> None:
    """Remove uploads abandonados."""
    for path in storage.temp_dir.glob("*"):
        try:
            if path.is_file() and time.time() - path.stat().st_mtime > max_age:
                path.unlink()
        except OSError:
            logger.warning("Temporário não removido", extra={"file": path.name})


def run_cycle(service: PublishingService) -> None:
    error = None
    try:
        with service.sessions() as db:
            beat(db)
        recover_interrupted(service)
        # Consultas primeiro: um envio longo não atrasa a confirmação dos anteriores.
        for claim, handle in ((service.claim_poll, service.poll), (service.claim_due, service.execute)):
            for _ in range(MAX_PER_CYCLE):
                claimed = claim()
                if claimed is None:
                    break
                try:
                    handle(*claimed)
                except Exception:
                    # A concessão vence sozinha e a recuperação decide o que fazer.
                    logger.exception("Erro inesperado na publicação", extra={"post_id": str(claimed[0])})
                    error = "Erro inesperado em uma publicação; veja os logs."
        cleanup_temp(service.storage)
        with service.sessions() as db:
            beat(db, error)
    except SQLAlchemyError:
        logger.exception("Banco de dados indisponível")
