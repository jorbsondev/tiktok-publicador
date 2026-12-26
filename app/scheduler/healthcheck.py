"""Usado pelo Docker: falha se o worker parou de dar sinal de vida."""
import sys

from app.database.connection import get_session_factory
from app.services.settings_service import scheduler_state

if __name__ == "__main__":
    with get_session_factory()() as db:
        sys.exit(0 if scheduler_state(db).running else 1)
