"""Keep a local account reset exclusive with authenticated HTTP operations."""

from contextlib import contextmanager

from fastapi import HTTPException

_active: dict[str, int] = {}
_resetting: set[str] = set()


def account_is_resetting(actor: str) -> bool:
    return actor in _resetting


def admit_request(request, actor: str) -> None:
    if actor in _resetting:
        raise HTTPException(status_code=409, detail="Account reset is in progress.")
    if request is None or request.scope["type"] != "http":
        return
    if getattr(request.state, "account_actor", None) is not None:
        return
    request.state.account_actor = actor
    _active[actor] = _active.get(actor, 0) + 1


@contextmanager
def resetting(actor: str):
    # The reset's own HTTP request is the only admitted operation.
    if actor in _resetting or _active.get(actor, 0) > 1:
        raise HTTPException(
            status_code=409, detail="Wait for current account operations to finish."
        )
    _resetting.add(actor)
    try:
        yield
    finally:
        _resetting.remove(actor)


class AccountLifecycleMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            actor = scope.get("state", {}).get("account_actor")
            if actor is not None:
                remaining = _active[actor] - 1
                if remaining:
                    _active[actor] = remaining
                else:
                    _active.pop(actor)
