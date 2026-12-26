class DomainError(Exception):
    """Regra de negócio violada; a mensagem é exibida ao usuário."""


class NotFoundError(DomainError):
    pass
