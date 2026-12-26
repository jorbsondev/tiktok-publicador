# OAuth (Login Kit para web)

1. No portal, cadastre `https://SEU_DOMINIO/oauth/tiktok/callback`: HTTPS, sem parâmetros e sem `#`.
2. Defina `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` e `TIKTOK_REDIRECT_URI` com o mesmo endereço.
3. Em Configurações, use **Conectar conta**.

Em desenvolvimento, use um túnel HTTPS e aponte `APP_BASE_URL` e `TIKTOK_REDIRECT_URI` para ele.

- `state` aleatório, ligado à sessão, de uso único e válido por 10 minutos.
- A troca do código ocorre só no servidor. A senha do TikTok nunca é pedida.
- O token de acesso dura 2 h e é renovado sob trava no banco, pois cada `refresh_token` vale uma vez. A autorização dura 180 dias.
- Desconectar apaga os tokens e pede a revogação. Fica bloqueado durante um envio.
- Conectar outra conta substitui a anterior, e os agendamentos já consentidos pedem nova confirmação.
- `username` exige o escopo `user.info.profile` (`TIKTOK_EXTRA_SCOPES`).
