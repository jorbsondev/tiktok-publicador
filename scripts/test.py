"""Roda as suítes ao mesmo tempo, cada uma em seu banco de um PostgreSQL embutido: python -m scripts.test"""
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pgserver
import psycopg

SUITES = {
    "unit": ["tests/unit"],
    "worker": ["tests/integration/test_worker.py"],
    "integration": ["tests/integration", "--ignore=tests/integration/test_worker.py"],
    "e2e": ["tests/e2e"],
}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tkpub-pg-", ignore_cleanup_errors=True) as folder:
        server = pgserver.get_server(Path(folder))
        try:
            uri = server.get_uri()
            with psycopg.connect(uri, autocommit=True) as c:
                # Dados descartáveis: sem gravação síncrona em disco.
                c.execute("ALTER SYSTEM SET fsync = off")
                c.execute("ALTER SYSTEM SET synchronous_commit = off")
                c.execute("SELECT pg_reload_conf()")
                for name in SUITES:
                    c.execute(f"CREATE DATABASE test_{name}")
            results: dict[str, subprocess.CompletedProcess] = {}

            def run(name: str, args: list[str]) -> None:
                url = uri.rsplit("/", 1)[0].replace("postgresql://", "postgresql+psycopg://", 1) + f"/test_{name}"
                results[name] = subprocess.run(
                    [sys.executable, "-m", "pytest", *args, "-p", "no:cacheprovider", "--tb=short", *sys.argv[1:]],
                    env={**os.environ, "TEST_DATABASE_URL": url}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

            threads = [threading.Thread(target=run, args=item) for item in SUITES.items()]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            server.cleanup()
        for name in SUITES:
            print(f"=== {name}", flush=True)
            sys.stdout.buffer.write(results[name].stdout)
            sys.stdout.flush()
        return max(r.returncode for r in results.values())


if __name__ == "__main__":
    sys.exit(main())
