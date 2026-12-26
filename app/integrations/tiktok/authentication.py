"""OAuth 2.0 do Login Kit para web."""
from dataclasses import dataclass
from urllib.parse import urlencode

from app.config import get_settings
from app.integrations.tiktok.client import TikTokClient
from app.integrations.tiktok.exceptions import TikTokTransportError


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int
    open_id: str
    scope: str

    @classmethod
    def parse(cls, body: dict) -> "TokenSet":
        try:
            return cls(body["access_token"], body["refresh_token"], int(body["expires_in"]),
                       int(body["refresh_expires_in"]), body["open_id"], body.get("scope", ""))
        except (KeyError, TypeError, ValueError) as exc:
            raise TikTokTransportError("Resposta de autorização incompleta.", sent=True) from exc


def authorization_url(state: str) -> str:
    s = get_settings()
    return s.tiktok_authorize_url + "?" + urlencode({
        "client_key": s.tiktok_client_key, "response_type": "code", "scope": ",".join(s.requested_scopes),
        "redirect_uri": s.tiktok_redirect_uri, "state": state, "disable_auto_auth": 1,
    })


def _credentials() -> dict:
    s = get_settings()
    return {"client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret}


def exchange_code(client: TikTokClient, code: str) -> TokenSet:
    return TokenSet.parse(client.oauth("token", {
        **_credentials(), "code": code, "grant_type": "authorization_code",
        "redirect_uri": get_settings().tiktok_redirect_uri}))


def refresh(client: TikTokClient, refresh_token: str) -> TokenSet:
    return TokenSet.parse(client.oauth("token", {
        **_credentials(), "grant_type": "refresh_token", "refresh_token": refresh_token}))


def revoke(client: TikTokClient, access_token: str) -> None:
    client.oauth("revoke", {**_credentials(), "token": access_token})


def user_info(client: TikTokClient, token: str, scopes: list[str]) -> dict:
    fields = ["open_id", "avatar_url", "display_name"]
    if "user.info.profile" in scopes:
        fields.append("username")
    data = client.api("GET", "user/info/", token, params={"fields": ",".join(fields)})
    return data.get("user") or {}
