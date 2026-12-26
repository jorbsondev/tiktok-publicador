# Banco de dados

PostgreSQL 16+, SQLAlchemy 2, Alembic. Datas em `timestamptz` (UTC); a conversão para o fuso ocorre na tela.

| Tabela | Uso |
|---|---|
| `videos` | Arquivo e metadados. Extras: `fps`, `thumbnail_path`, `validation_issues` |
| `scheduled_posts` | Publicações |
| `publication_logs` | Eventos e alterações (`metadata` JSONB) |
| `tiktok_accounts` | Conta e tokens cifrados. Extra: `scopes`. Índice único: uma só conectada |
| `users`, `user_sessions` | Acesso ao sistema |
| `app_settings` | Fuso, limite de upload e sinal de vida do agendador |

Colunas adicionais de `scheduled_posts`: `brand_organic`, `brand_content`, `consent_at`, `account_id` (consentimento); `retry_safe`, `outcome_unknown`, `transfer_method`, `tiktok_post_ids`, `manual_done_at` (resultado); `lease_token`, `lease_until`, `next_attempt_at`, `next_poll_at`, `init_requested_at`, `transfer_completed_at` (worker).

Restrições: estados e modos válidos; data obrigatória fora de rascunho/cancelado; `PUBLISHED` só com `DIRECT_POST`; `publish_id` único.

```sh
alembic upgrade head
alembic revision --autogenerate -m "descrição"
```
