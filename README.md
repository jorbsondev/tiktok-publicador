# TikTok Publisher

Organiza vídeos, prepara legendas, agenda e acompanha publicações de **uma conta** do TikTok, usando só a API oficial.

| Modo | O que acontece no horário | Exige |
|---|---|---|
| Manual | Lembrete no painel; você baixa o vídeo, copia a legenda e publica | nada |
| Rascunho | O vídeo vai para a caixa de entrada do TikTok; você conclui no aplicativo | escopo `video.upload` aprovado |
| Direct Post | Publicação direta, confirmada pelo TikTok | escopo `video.publish` aprovado e auditoria |

> **Leia antes de pedir a auditoria:** as diretrizes do TikTok não aceitam ferramentas de uso privado ou que só publiquem nas contas do próprio dono. A aprovação pode ser negada; o modo manual funciona sem ela. Ver [COMPLIANCE](docs/COMPLIANCE.md).

## Arquitetura

FastAPI + Jinja2/HTMX (web), APScheduler (processo separado), PostgreSQL 16 (fonte da verdade), disco local ou S3, Nginx. Detalhes em [ARCHITECTURE](docs/ARCHITECTURE.md).

## Instalação com Docker

```sh
cp .env.example .env
docker run --rm python:3.12-slim sh -c "pip -q install cryptography && python -c \"import secrets; from cryptography.fernet import Fernet as F; print('APP_SECRET_KEY='+secrets.token_urlsafe(48)); print('POSTGRES_PASSWORD='+secrets.token_hex(24)); print('TIKTOK_ACCESS_TOKEN_ENCRYPTION_KEY='+F.generate_key().decode())\""
# copie as três linhas para o .env
docker compose up -d --build --wait
docker compose exec web python -m scripts.create_user SEU_USUARIO
```

Abra http://localhost:8080. As migrações rodam na partida do serviço `web`.

## Desenvolvimento sem Docker

Requer Python 3.12 e FFmpeg no PATH. O PostgreSQL vem embutido (`pgserver`).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
python scripts/generate_secrets.py
python -m scripts.dev create-user SEU_USUARIO
python -m scripts.dev
```

Copie os valores impressos pelo quinto comando para o `.env` antes de seguir. `scripts.dev` sobe banco, web e agendador; os dados ficam em `.devdata/`.

## Configuração

Todas as variáveis estão comentadas em [.env.example](.env.example). Guarde `TIKTOK_ACCESS_TOKEN_ENCRYPTION_KEY`: sem ela os tokens salvos não podem ser lidos e a conta precisa ser reconectada.

- **TikTok e OAuth:** [TIKTOK_INTEGRATION](docs/TIKTOK_INTEGRATION.md) e [OAUTH](docs/OAUTH.md)
- **Armazenamento:** `STORAGE_TYPE=local` usa `STORAGE_PATH`; `s3` usa `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` e, em serviços compatíveis, `S3_ENDPOINT`. Mantenha o bucket privado. Trocar o tipo não migra os arquivos existentes.
- **Banco de dados:** [DATABASE](docs/DATABASE.md)
- **Produção:** [DEPLOYMENT](docs/DEPLOYMENT.md)

## Testes

```sh
python -m scripts.test        # suítes em paralelo, com PostgreSQL embutido
```

Para usar outro PostgreSQL: `TEST_DATABASE_URL=... python -m pytest`. **O banco indicado é apagado.** O TikTok é simulado; nenhum teste publica nada.

## Solução de problemas

| Sintoma | Causa provável |
|---|---|
| Agendador “Parado” no painel | Veja `docker compose logs scheduler` |
| “Pedido recusado por segurança” | Página antiga aberta, ou `APP_BASE_URL` diferente do endereço usado |
| Erro 400 “Invalid host” | O domínio não é o de `APP_BASE_URL` |
| Login não persiste | `APP_BASE_URL` com https acessado por http |
| “Resultado desconhecido” | Confira no aplicativo do TikTok e escolha a ação na página da publicação |
| `url_ownership_unverified` | Prefixo não verificado em *URL properties* |
| Upload falha em arquivo grande | Limite em Configurações, `UPLOAD_MAX_SIZE_MB` ou `client_max_body_size` do proxy externo |
