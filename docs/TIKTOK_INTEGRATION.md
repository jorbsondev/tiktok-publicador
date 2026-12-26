# Integração com o TikTok

Conferida na documentação oficial em 26/12/2026. Reveja antes de alterar: https://developers.tiktok.com/docs/en/content-posting-api-overview

| Operação | Endpoint (base `https://open.tiktokapis.com`) | Limite por usuário |
|---|---|---|
| Dados do criador | `POST /v2/post/publish/creator_info/query/` | 20/min |
| Direct Post | `POST /v2/post/publish/video/init/` | 6/min |
| Rascunho | `POST /v2/post/publish/inbox/video/init/` | 6/min |
| Status | `POST /v2/post/publish/status/fetch/` | 30/min |
| Token, renovação / revogação | `POST /v2/oauth/token/`, `/v2/oauth/revoke/` | |
| Perfil | `GET /v2/user/info/` | |

## Requisitos de vídeo

MP4 (recomendado), MOV ou WebM; H.264 (recomendado), H.265, VP8 ou VP9; 23 a 60 fps; 360 a 4096 px por lado; até 10 min (o limite real vem de `max_video_post_duration_sec`); até 4 GB. Para mudar sem mexer no código: `VIDEO_CONTAINERS`, `VIDEO_CODECS`, `VIDEO_MIN_FPS`, `VIDEO_MAX_FPS`, `VIDEO_MIN_DIMENSION`, `VIDEO_MAX_DIMENSION`, `VIDEO_MAX_DURATION_SECONDS`, `VIDEO_MAX_SIZE_MB`.

## Transferência

- **`PULL_FROM_URL`** (recomendado para arquivos no servidor): verifique `https://SEU_DOMINIO/media/` em *URL properties* e defina `TIKTOK_VERIFIED_URL_PREFIX`. Os endereços são assinados e valem 3 h.
- **`FILE_UPLOAD`**: até 64 MB em um bloco; acima, blocos de 10 MiB em ordem. A documentação o indica para arquivos no aparelho do usuário; serve de alternativa sem domínio verificado.

## Particularidades

- O endpoint de rascunho não recebe legenda. A tela oferece o botão de copiar.
- No Direct Post, a “Legenda” é enviada no campo `title` da API; o “Título interno” não é enviado.
- Até 5 rascunhos pendentes em 24 h.
- `PUBLISH_COMPLETE` em um rascunho (concluído por você no aplicativo) gera um evento, mas o estado continua `UPLOADED_TO_INBOX`.
- Webhook `POST /webhooks/tiktok`: trata `authorization.removed`. Os eventos de publicação documentados são do Video Kit, por isso o resultado vem da consulta de status.

## Ativação

1. Crie o aplicativo, adicione Login Kit e Content Posting API e peça os escopos.
2. Preencha as credenciais e conecte a conta ([OAUTH](OAUTH.md)).
3. Com o escopo aprovado, ative `TIKTOK_DRAFT_UPLOAD_ENABLED` ou `TIKTOK_DIRECT_POST_ENABLED` e **conecte de novo**.
4. `TIKTOK_APP_AUDITED=true` só após a aprovação da auditoria. Antes disso, só “Somente eu” em conta privada, e em produção o Direct Post fica bloqueado.
