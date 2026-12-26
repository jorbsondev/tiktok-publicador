class TikTokError(Exception):
    """Base dos erros da integração."""


class TikTokAPIError(TikTokError):
    """O TikTok respondeu com erro."""

    def __init__(self, code: str, message: str = "", http_status: int = 0, log_id: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code, self.message, self.http_status, self.log_id = code, message, http_status, log_id

    @property
    def server_side(self) -> bool:
        return self.http_status >= 500


class TikTokTransportError(TikTokError):
    """Sem resposta utilizável. `sent=False` garante que o pedido não saiu daqui."""

    def __init__(self, message: str, sent: bool) -> None:
        super().__init__(message)
        self.sent = sent


class TikTokAuthError(TikTokError):
    """Conta desconectada ou autorização expirada: o usuário precisa conectar de novo."""


class UploadURLExpired(TikTokError):
    """A upload_url (válida por 1 hora) não aceita mais dados."""


# Textos exibidos ao usuário.
MESSAGES = {
    "access_token_invalid": "A autorização do TikTok expirou. Conecte a conta novamente.",
    "scope_not_authorized": "A conta não concedeu a permissão necessária. Conecte novamente e autorize.",
    "privacy_level_option_mismatch": "A privacidade escolhida não está mais disponível para a conta.",
    "reached_active_user_cap": "O aplicativo atingiu o limite diário de contas publicando. Tente amanhã.",
    "spam_risk_too_many_posts": "A conta atingiu o limite diário de publicações por API. Tente mais tarde.",
    "spam_risk_too_many_pending_share": "Há 5 rascunhos pendentes nas últimas 24 horas. Publique ou descarte "
                                        "algum no aplicativo do TikTok e tente de novo.",
    "spam_risk_user_banned_from_posting": "O TikTok bloqueou esta conta para novas publicações.",
    "unaudited_client_can_only_post_to_private_accounts":
        "O aplicativo ainda não foi auditado: só publica em contas privadas.",
    "url_ownership_unverified": "O domínio dos vídeos não está verificado no TikTok for Developers.",
    "rate_limit_exceeded": "Limite de chamadas ao TikTok atingido.",
    "invalid_param": "O TikTok recusou os dados enviados.",
    "invalid_publish_id": "O TikTok não reconhece esta operação.",
    "token_not_authorized_for_specified_publish_id": "A operação pertence a outra conta do TikTok.",
    # fail_reason da consulta de status
    "auth_removed": "O acesso do aplicativo foi removido durante o envio.",
    "duration_check_failed": "Duração do vídeo fora do permitido.",
    "file_format_check_failed": "Formato do vídeo não aceito.",
    "frame_rate_check_failed": "Taxa de quadros não aceita.",
    "picture_size_check_failed": "Resolução não aceita.",
    "internal": "Falha interna do TikTok.",
    "video_pull_failed": "O TikTok não conseguiu baixar o vídeo do servidor.",
    "publish_cancelled": "O envio foi cancelado.",
    "spam_risk": "O TikTok considerou a publicação arriscada.",
    "spam_risk_text": "O TikTok considerou o texto arriscado ou spam.",
}


def describe(code: str, fallback: str = "") -> str:
    text = MESSAGES.get(code)
    if text is None:
        return f"Erro do TikTok ({code}). {fallback}".strip()
    return f"{text} ({code})"
