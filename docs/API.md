# Rotas

Todas exigem sessão, exceto as marcadas com *. Todo `POST` de formulário exige `csrf_token`.

| Rota | Função |
|---|---|
| `GET/POST /login`*, `POST /logout` | Acesso |
| `GET /` | Painel |
| `GET /videos`, `/videos/upload` | Vídeos |
| `POST /api/videos` | Upload: corpo bruto, cabeçalhos `X-CSRF-Token` e `X-Filename` (codificado como URL). Devolve JSON |
| `GET /videos/{id}/file[?download=1]`, `/videos/{id}/thumb` | Arquivo (aceita `Range`) e miniatura |
| `POST /videos/{id}/delete` | Exclui vídeo sem publicações |
| `GET /queue`, `/history`, `/calendar?view=month\|week\|day&day=AAAA-MM-DD` | Listagens |
| `GET /posts/new`, `/posts/{id}`, `/posts/{id}/edit` | Formulário e detalhes |
| `POST /posts`, `/posts/{id}` | Cria ou edita; `action=schedule` ou `draft` |
| `POST /posts/{id}/cancel`, `/retry`, `/check`, `/repeat`, `/move`, `/manual-done`, `/confirm-not-published` | Ações |
| `GET /settings`, `POST /settings/preferences`, `/settings/tiktok/verify`, `/settings/tiktok/disconnect` | Configurações |
| `GET /oauth/tiktok/start`, `/oauth/tiktok/callback` | OAuth |
| `GET/HEAD /media/{id}/{validade}/{assinatura}/{arquivo}`* | Download assinado para o TikTok |
| `POST /webhooks/tiktok`* | Webhook com assinatura verificada |
| `GET /health/live`*, `/health/ready`* | Saúde |

Com o cabeçalho `HX-Request`, as telas devolvem só o trecho atualizado.
