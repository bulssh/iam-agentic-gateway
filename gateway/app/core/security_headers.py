"""En-têtes de sécurité pour les réponses de l'API et sa documentation."""
import re
import secrets

from fastapi import FastAPI, Request
from fastapi.openapi.docs import (
    get_redoc_html,
    get_swagger_ui_html,
    get_swagger_ui_oauth2_redirect_html,
)
from fastapi.responses import HTMLResponse, PlainTextResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DOCS_CDN = "https://cdn.jsdelivr.net"


def security_headers(headers: MutableHeaders, scheme: str) -> None:
    headers.setdefault("Content-Security-Policy", API_CSP)
    headers["X-Frame-Options"] = "DENY"
    headers["X-Content-Type-Options"] = "nosniff"
    if scheme == "https" and settings.HSTS_MAX_AGE_SECONDS:
        headers["Strict-Transport-Security"] = f"max-age={settings.HSTS_MAX_AGE_SECONDS}"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                security_headers(MutableHeaders(scope=message), scope.get("scheme", "http"))
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def server_error(request: Request, _exc: Exception) -> PlainTextResponse:
    # Le gestionnaire des erreurs 500 se trouve en dehors des middlewares applicatifs.
    response = PlainTextResponse("Internal Server Error", status_code=500)
    security_headers(response.headers, request.url.scheme)
    return response


def _documentation_html(response: HTMLResponse) -> HTMLResponse:
    nonce = secrets.token_urlsafe(24)
    html = re.sub(r"<script(?=[\s>])", f'<script nonce="{nonce}"', response.body.decode("utf-8"))
    policy = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
        f"script-src 'nonce-{nonce}' {DOCS_CDN}; "
        f"style-src 'unsafe-inline' {DOCS_CDN} https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "img-src 'self' data: https://fastapi.tiangolo.com; "
        "connect-src 'self'; worker-src blob:; form-action 'self'"
    )
    return HTMLResponse(html, headers={"Content-Security-Policy": policy})


def register_documentation(app: FastAPI) -> None:
    openapi_url = app.openapi_url
    if not openapi_url:
        return

    redirect_path = "/docs/oauth2-redirect"

    async def swagger(request: Request) -> HTMLResponse:
        prefix = request.scope.get("root_path", "").rstrip("/")
        return _documentation_html(get_swagger_ui_html(
            openapi_url=prefix + openapi_url,
            title=f"{app.title} – Swagger UI",
            oauth2_redirect_url=prefix + redirect_path,
            swagger_ui_parameters={"validatorUrl": None},
        ))

    async def redoc(request: Request) -> HTMLResponse:
        prefix = request.scope.get("root_path", "").rstrip("/")
        return _documentation_html(get_redoc_html(openapi_url=prefix + openapi_url, title=f"{app.title} – ReDoc"))

    async def oauth2_redirect(_request: Request) -> HTMLResponse:
        return _documentation_html(get_swagger_ui_oauth2_redirect_html())

    app.add_route("/docs", swagger, include_in_schema=False)
    app.add_route("/redoc", redoc, include_in_schema=False)
    app.add_route(redirect_path, oauth2_redirect, include_in_schema=False)
