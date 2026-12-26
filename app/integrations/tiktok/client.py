"""Cliente HTTP da API oficial. Só converte respostas; não decide repetir nada."""
from typing import Any

import httpx

from app.config import get_settings
from app.integrations.tiktok.exceptions import TikTokAPIError, TikTokTransportError

_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol)


class TikTokClient:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        s = get_settings()
        self.base = f"{s.tiktok_api_base_url.rstrip('/')}/{s.tiktok_api_version}"
        # Sem redirecionamentos: um token nunca segue para outro host.
        self.http = httpx.Client(timeout=httpx.Timeout(30, write=120, read=60), transport=transport,
                                 follow_redirects=False)

    def close(self) -> None:
        self.http.close()

    def send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            return self.http.request(method, url, **kwargs)
        except _NOT_SENT as exc:
            raise TikTokTransportError("Sem conexão com o TikTok.", sent=False) from exc
        except httpx.HTTPError as exc:
            raise TikTokTransportError("A conexão com o TikTok caiu antes da resposta.", sent=True) from exc

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            return body
        if response.status_code >= 400:
            raise TikTokAPIError("http_error", f"HTTP {response.status_code}", response.status_code)
        raise TikTokTransportError("Resposta inesperada do TikTok.", sent=True)

    def api(self, method: str, path: str, token: str, *, json: dict | None = None,
            params: dict | None = None) -> dict:
        """Chamada autenticada; devolve `data`. O erro vem em error.code, às vezes com HTTP 200."""
        headers = {"Authorization": f"Bearer {token}"}
        if method == "POST":
            headers["Content-Type"] = "application/json; charset=UTF-8"
        response = self.send(method, f"{self.base}/{path}", headers=headers, json=json, params=params)
        body = self._json(response)
        error = body.get("error") or {}
        code = error.get("code", "ok" if response.is_success else "http_error")
        if code != "ok" or not response.is_success:
            raise TikTokAPIError(code if code != "ok" else "http_error", error.get("message", ""),
                                 response.status_code, error.get("log_id", ""))
        return body.get("data") or {}

    def oauth(self, path: str, form: dict) -> dict:
        response = self.send("POST", f"{self.base}/oauth/{path}/", data=form)
        if response.is_success and not response.content.strip():
            return {}
        body = self._json(response)
        if body.get("error") or not response.is_success:
            raise TikTokAPIError(str(body.get("error") or "http_error"), str(body.get("error_description", "")),
                                 response.status_code, str(body.get("log_id", "")))
        return body
