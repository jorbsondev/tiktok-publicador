"""Cria o usuário de acesso ou troca a senha: python -m scripts.create_user NOME"""
import getpass
import sys

from app.database.connection import get_session_factory
from app.services.auth_service import set_password


def main() -> None:
    username = sys.argv[1] if len(sys.argv) > 1 else input("Usuário: ")
    if sys.stdin.isatty():
        password = getpass.getpass("Senha (mínimo 12 caracteres): ")
        if password != getpass.getpass("Repita a senha: "):
            sys.exit("As senhas não conferem.")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    with get_session_factory()() as db:
        try:
            set_password(db, username, password)
        except ValueError as exc:
            sys.exit(str(exc))
    print(f"Usuário {username} pronto.")


if __name__ == "__main__":
    main()
