"""Imprime valores novos para APP_SECRET_KEY, POSTGRES_PASSWORD e a chave de criptografia dos tokens."""
import secrets

from cryptography.fernet import Fernet

print(f"APP_SECRET_KEY={secrets.token_urlsafe(48)}")
print(f"POSTGRES_PASSWORD={secrets.token_hex(24)}")
print(f"TIKTOK_ACCESS_TOKEN_ENCRYPTION_KEY={Fernet.generate_key().decode()}")
