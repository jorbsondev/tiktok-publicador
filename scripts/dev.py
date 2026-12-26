"""Ambiente de desenvolvimento sem Docker: PostgreSQL embutido, migrações, web e agendador.

    python -m scripts.dev          (Ctrl+C encerra tudo)
Requer requirements-dev.txt e o .env preenchido. Ignora DATABASE_URL.
"""
import os
import subprocess
import sys
import time

import pgserver

from app.config import ROOT

PORT = os.environ.get("PORT", "8080")


def main() -> None:
    data = ROOT / ".devdata" / "pg"
    data.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(data)
    env = {**os.environ, "DATABASE_URL": server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)}
    children = []
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
        if len(sys.argv) > 2 and sys.argv[1] == "create-user":
            subprocess.run([sys.executable, "-m", "scripts.create_user", sys.argv[2]], cwd=ROOT, env=env, check=True)
            return
        children = [subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT, env=env) for args in (
            ["uvicorn", "app.main:app", "--port", PORT, "--no-access-log"], ["app.scheduler.worker"])]
        while all(c.poll() is None for c in children):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            child.terminate()
        for child in children:
            child.wait(timeout=30)
        server.cleanup()


if __name__ == "__main__":
    main()
