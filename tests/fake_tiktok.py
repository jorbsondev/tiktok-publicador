"""Servidor do TikTok simulado, com os formatos da documentação oficial."""
import json
from collections import defaultdict
from urllib.parse import parse_qs

import httpx

OK = {"code": "ok", "message": "", "log_id": "log"}
CREATOR = {"creator_username": "conta", "creator_nickname": "Conta Teste", "creator_avatar_url": "https://cdn.test/a.jpg",
           "privacy_level_options": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
           "comment_disabled": False, "duet_disabled": True, "stitch_disabled": False, "max_video_post_duration_sec": 300}


def api_error(code, status=400):
    return httpx.Response(status, json={"data": {}, "error": {"code": code, "message": "m", "log_id": "l"}})


def ok(data):
    return httpx.Response(200, json={"data": data, "error": OK})


class FakeTikTok:
    def __init__(self):
        self.calls = []            # (rota, requisição)
        self.queued = defaultdict(list)  # respostas específicas, usadas em ordem
        self.status = {"status": "PUBLISH_COMPLETE"}
        self.uploaded = b""
        self.token_serial = 1
        self.transport = httpx.MockTransport(self.handle)

    def on(self, route, *responses):
        self.queued[route] += responses

    def count(self, route):
        return sum(1 for r, _ in self.calls if r == route)

    def body(self, route):
        return json.loads(next(req for r, req in reversed(self.calls) if r == route).content)

    def handle(self, request):
        request.read()
        path = request.url.path
        route = "upload" if request.url.host == "upload.test" else {
            "/v2/post/publish/creator_info/query/": "creator", "/v2/post/publish/video/init/": "direct",
            "/v2/post/publish/inbox/video/init/": "draft", "/v2/post/publish/status/fetch/": "status",
            "/v2/oauth/token/": "token", "/v2/oauth/revoke/": "revoke", "/v2/user/info/": "user"}[path]
        self.calls.append((route, request))
        if self.queued[route]:
            answer = self.queued[route].pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return getattr(self, "_" + route)(request)

    def _creator(self, _):
        return ok(CREATOR)

    def _direct(self, request):
        data = {"publish_id": f"v_pub~{len(self.calls)}"}
        if json.loads(request.content)["source_info"]["source"] == "FILE_UPLOAD":
            data["upload_url"] = "https://upload.test/video/?upload_id=1&upload_token=t"
        return ok(data)

    _draft = _direct

    def _status(self, _):
        return ok(self.status)

    def _upload(self, request):
        self.uploaded += request.content
        last, total = request.headers["content-range"].split("-")[1].split("/")
        return httpx.Response(201 if int(last) + 1 == int(total) else 206)

    def _token(self, request):
        form = parse_qs(request.content.decode())
        self.token_serial += 1
        assert form["client_secret"] == ["segredo-teste"]
        return httpx.Response(200, json={
            "access_token": f"token-{self.token_serial}", "refresh_token": f"refresh-{self.token_serial}",
            "expires_in": 7200, "refresh_expires_in": 15552000, "open_id": "open-1", "token_type": "Bearer",
            "scope": "user.info.basic,video.publish,video.upload"})

    def _revoke(self, _):
        return httpx.Response(200, json={})

    def _user(self, _):
        return ok({"user": {"open_id": "open-1", "display_name": "Conta Teste", "avatar_url": "https://cdn.test/a.jpg"}})
