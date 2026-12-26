# Arquitetura

```
navegador ── nginx ── web (FastAPI) ──┐
                                      ├── PostgreSQL
              scheduler (APScheduler) ┘
web e scheduler ── armazenamento (disco ou S3)
web e scheduler ── open.tiktokapis.com
TikTok ── /media/… assinado (PULL_FROM_URL) ── web
```

- `app/routes`: HTTP, sessão, CSRF. `app/services`: regras. `app/integrations/tiktok`: só a API oficial. `app/scheduler`: ciclo e recuperação.

## Ciclo do worker (30 s por padrão)

1. Registra sinal de vida.
2. Trata operações interrompidas (`recovery.py`).
3. Consulta o status de operações com `publish_id`.
4. Reserva publicações vencidas (`FOR UPDATE SKIP LOCKED`) e executa.

O APScheduler só dispara o ciclo; nada depende de tarefas em memória.

## Estados

| De | Para |
|---|---|
| DRAFT | SCHEDULED, CANCELLED |
| SCHEDULED | DRAFT, READY, CANCELLED |
| READY | PROCESSING, RETRY_PENDING, MANUAL_ACTION_REQUIRED, FAILED, SCHEDULED |
| PROCESSING | PUBLISHING, UPLOADED_TO_INBOX, PUBLISHED, RETRY_PENDING, MANUAL_ACTION_REQUIRED, FAILED |
| PUBLISHING | PUBLISHED, RETRY_PENDING, MANUAL_ACTION_REQUIRED, FAILED |
| RETRY_PENDING | READY, SCHEDULED, DRAFT, CANCELLED |
| FAILED | SCHEDULED, DRAFT, RETRY_PENDING, CANCELLED |
| MANUAL_ACTION_REQUIRED | SCHEDULED, DRAFT, PROCESSING (só nova consulta), CANCELLED |
| PUBLISHED, UPLOADED_TO_INBOX, CANCELLED | finais |

## Como a duplicação é evitada

- Cada reserva tem um `lease_token`. Quem o perde não consegue gravar.
- A intenção (`PROCESSING`) é gravada antes da inicialização; o `publish_id`, logo depois.

| Interrupção | Decisão |
|---|---|
| Antes da inicialização, ou pedido que não saiu daqui | repete (até 3 tentativas) |
| Inicialização sem resposta, `FILE_UPLOAD` | repete: sem os bytes nada é publicado |
| Inicialização sem resposta, `PULL_FROM_URL` | **resultado desconhecido**: exige conferência do usuário |
| Queda durante o envio do arquivo | consulta o status; repete só se os bytes estão incompletos |
| Sem conclusão em 24 h | resultado desconhecido |

## Segurança

Senha com Argon2; sessão no servidor com token em hash; cookies `HttpOnly`/`SameSite`/`Secure`; CSRF por sessão mais checagem de origem; CSP sem código embutido; sem CORS; limite de tentativas de login; tokens com Fernet; logs JSON com credenciais ocultas; validação do vídeo por FFprobe restrito a arquivos locais. O limitador fica em memória, então o serviço web roda com um processo.
