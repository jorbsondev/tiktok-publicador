# Plano de desenvolvimento

## Ambiente analisado (26/12/2026)

| Item | Situação |
|---|---|
| Python 3.12, FFmpeg/FFprobe | disponíveis |
| Docker, WSL, PostgreSQL | ausentes nesta máquina |

Por isso o desenvolvimento e os testes usam `pgserver` (PostgreSQL 16 real, instalado via pip). Os arquivos Docker são validados pelo GitHub Actions (`.github/workflows/ci.yml`).

## Decisões técnicas

1. **Raiz do projeto** é `tiktok-publicador/`; a árvore pedida (`app/`, `migrations/`...) fica diretamente nela.
2. **SQLAlchemy síncrono + psycopg 3.** Uso de um só usuário; o FastAPI executa as rotas em threads. Só o upload é assíncrono, para gravar em blocos.
3. **PostgreSQL como fonte da verdade.** O APScheduler só dispara o ciclo. Reservas usam `FOR UPDATE SKIP LOCKED` e um token de concessão (*lease*) com validade.
4. **Idempotência.** A intenção é gravada antes da chamada ao TikTok e o `publish_id` logo depois. Resultado desconhecido nunca é repetido sem verificação.
5. **`PUBLISHED` só para Direct Post confirmado** (`PUBLISH_COMPLETE`), garantido também por restrição no banco. Rascunho termina em `UPLOADED_TO_INBOX`; o modo manual permanece em `MANUAL_ACTION_REQUIRED`, com a data informada pelo usuário.
6. **`PULL_FROM_URL` é o preferido** quando há prefixo verificado; as diretrizes o indicam para arquivos que já estão no servidor. Sem prefixo, usa `FILE_UPLOAD`.
7. **Consentimento** é dado na tela, com dados atuais do criador, e vale para um conteúdo e uma conta. Editar o conteúdo ou trocar de conta o invalida.
8. **Tabelas e colunas extras:** `users`, `user_sessions`, `app_settings`, e colunas de controle em `scheduled_posts` (ver `docs/DATABASE.md`).
9. **Interface própria em CSS**, sem CDN, para manter uma CSP restritiva.

## Etapas

- [x] 1. Planejamento
- [x] 2. Infraestrutura
- [x] 3. Backend
- [x] 4. Interface
- [x] 5. Scheduler
- [x] 6. Integração TikTok
- [x] 7. Testes
- [x] 8. Finalização

## Dependências externas

- Aplicativo no TikTok for Developers, escopos aprovados e domínio HTTPS.
- Auditoria da Content Posting API para o Direct Post público. **Risco:** as diretrizes recusam ferramentas de uso privado ou que só publiquem nas contas do próprio dono (ver `docs/COMPLIANCE.md`).
