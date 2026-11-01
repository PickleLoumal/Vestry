"""Cloud-only HTTP boundary for existing, provider-native model adapters."""

from __future__ import annotations

import hashlib
import re
from functools import partial
from urllib.parse import quote

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import current_ai_usage_context
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.runtime.online_session import online_token, online_username


def managed_inference() -> bool:
    return settings.inference_mode == "managed"


def inference_unavailable_message(direct_message: str) -> str:
    if not managed_inference():
        return direct_message
    if not settings.inference_gateway_url:
        return (
            "Vestry AI cloud service has not been configured. "
            "Please contact Vestry support."
        )
    return (
        "Your online AI session is unavailable. "
        "Connect to the internet and sign in again."
    )


def managed_identity(provider: str) -> str:
    return hashlib.sha256(
        f"managed:v1:{settings.inference_gateway_url}:{get_ledger_owner_user_id()}:{provider}".encode()
    ).hexdigest()


async def route_request(provider: str, request: httpx.Request) -> None:
    if not managed_inference():
        return
    endpoint = settings.inference_gateway_url
    if not endpoint:
        raise RuntimeError("Vestry AI service is not configured by the operator")
    origin = httpx.URL(endpoint)
    if origin.scheme != "https" or origin.userinfo or origin.query or origin.fragment:
        raise RuntimeError("Vestry AI service requires a public HTTPS URL")
    token = online_token()
    if not token:
        raise RuntimeError("Sign in to Vestry online to use AI")

    path = request.url.path.rstrip("/")
    model = None
    if request.method == "HEAD" or (
        request.method == "GET" and path.endswith("/models")
    ):
        operation = "health"
    elif request.method == "POST":
        endings = {
            "/responses": "responses",
            "/chat/completions": "chat-completions",
            "/systemone": "systemone",
            "/tools/search": "search",
            "/tools/fetch": "fetch",
        }
        operation = next(
            (value for suffix, value in endings.items() if path.endswith(suffix)), None
        )
        gemini = re.search(
            r"/models/([^/:]+):(generateContent|streamGenerateContent)$", path
        )
        if gemini and provider == "gemini":
            model, method = gemini.groups()
            operation = (
                "stream-generate-content"
                if method.startswith("stream")
                else "generate-content"
            )
        if operation is None:
            raise RuntimeError("Unsupported managed inference operation")
    else:
        raise RuntimeError("Unsupported managed inference method")

    # Never forward local provider keys, OAuth, cookies, gateway-control headers
    # or arbitrary base URLs. The cloud owns upstream routing and credentials.
    headers = {"authorization": f"Bearer {token}", "content-type": "application/json"}
    usage_context = current_ai_usage_context()
    # Chat calls share their durable thread ID, including nested tools and retries.
    # Background workflows without a chat thread share their existing run ID.
    session_id = usage_context.session_id or usage_context.run_id
    if session_id:
        headers["x-vestry-session-id"] = session_id
    if username := online_username():
        headers["x-vestry-username"] = quote(username, safe="")
    for name in ("content-length", "transfer-encoding"):
        if name in request.headers:
            headers[name] = request.headers[name]
    if model:
        headers["x-vestry-model"] = model
    request.headers.clear()
    request.headers.update(headers)
    request.url = httpx.URL(
        f"{endpoint.rstrip('/')}/v1/inference/{provider}/{operation}"
    )
    request.headers["host"] = request.url.netloc.decode()


def inference_http_client(provider: str, **kwargs) -> httpx.AsyncClient:
    # SDK redirects must not send a user's access token to another origin.
    if managed_inference():
        kwargs["verify"] = True
    kwargs["follow_redirects"] = False
    kwargs["event_hooks"] = {"request": [partial(route_request, provider)]}
    return httpx.AsyncClient(**kwargs)
