"""A small in-process HTTP client for the app, standard library only: each
request goes straight to the ASGI app — no server, no network. It keeps
cookies between requests like a browser and does not follow redirects."""
from __future__ import annotations

import asyncio
import json
import urllib.parse
import uuid
from http.cookies import SimpleCookie


class Response:
    def __init__(self, status_code: int, headers: list[tuple[str, str]], body: bytes):
        self.status_code = status_code
        self.headers = headers
        self.body = body

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.body)

    def header(self, name: str) -> str:
        return next((v for k, v in self.headers if k == name.lower()), "")

    @property
    def location(self) -> str:
        return self.header("location")


def _multipart(fields: list[tuple[str, str]], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, content, content_type) in files.items():
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n")
        parts.append(head.encode() + content + b"\r\n")
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def _pairs(data) -> list[tuple[str, str]]:
    """Form or query fields as (name, value) pairs; a list value repeats its name."""
    if not data:
        return []
    items = data.items() if isinstance(data, dict) else data
    out = []
    for name, value in items:
        for v in (value if isinstance(value, (list, tuple)) else [value]):
            out.append((name, str(v)))
    return out


class Client:
    def __init__(self, app):
        self.app = app
        self.cookies: dict[str, str] = {}

    def get(self, path: str, params=None, headers: dict | None = None) -> Response:
        return self.request("GET", path, params=params, headers=headers)

    def post(self, path: str, data=None, files: dict | None = None, headers: dict | None = None) -> Response:
        if files:
            body, content_type = _multipart(_pairs(data), files)
        else:
            body, content_type = urllib.parse.urlencode(_pairs(data)).encode(), "application/x-www-form-urlencoded"
        return self.request("POST", path, body=body, content_type=content_type, headers=headers)

    def request(self, method: str, path: str, params=None, body: bytes = b"", content_type: str = "",
                headers: dict | None = None) -> Response:
        path, _, query = path.partition("?")
        extra = urllib.parse.urlencode(_pairs(params))
        query = "&".join(q for q in (query, extra) if q)
        raw = [("host", "testserver")]
        if self.cookies:
            raw.append(("cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items())))
        if method != "GET":
            raw += [("content-type", content_type), ("content-length", str(len(body)))]
        raw += [(k.lower(), v) for k, v in (headers or {}).items()]
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": urllib.parse.unquote(path), "raw_path": path.encode(),
            "query_string": query.encode(), "root_path": "",
            "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in raw],
            "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
        }
        response = asyncio.run(self._call(scope, body))
        self._keep_cookies(response)
        return response

    async def _call(self, scope: dict, body: bytes) -> Response:
        sent, done = False, asyncio.Event()
        status, headers, chunks = 500, [], []

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await done.wait()  # like a browser that stays connected until the answer is complete
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(k.decode("latin-1").lower(), v.decode("latin-1")) for k, v in message.get("headers", [])]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if not message.get("more_body"):
                    done.set()

        await self.app(scope, receive, send)
        return Response(status, headers, b"".join(chunks))

    def _keep_cookies(self, response: Response) -> None:
        for name, value in response.headers:
            if name != "set-cookie":
                continue
            for key, morsel in SimpleCookie(value).items():
                expired = "1970" in morsel["expires"] or morsel["max-age"] == "0"
                if expired or morsel.value in ("", "null"):
                    self.cookies.pop(key, None)
                else:
                    self.cookies[key] = morsel.value
