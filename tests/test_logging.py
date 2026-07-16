import logging

import pytest

from vestry.logging import _UvicornAccessFilter


def _access_record(method: str, full_path: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", method, full_path, "1.1", 200),
        exc_info=None,
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("DELETE", "/agents/sessions/session-1"),
        ("PATCH", "/agents/sessions/session-1"),
        ("PUT", "/agents/sessions/session-1/read-state"),
        ("GET", "/unrelated?next=/health"),
        ("GET", "/healthcheck"),
        ("GET", "/agents/sessions/session-1"),
        ("GET", "/agents/sessions/session-1/history/extra"),
    ],
)
def test_uvicorn_access_filter_keeps_mutations_and_unrelated_urls(
    method: str, path: str
) -> None:
    assert _UvicornAccessFilter().filter(_access_record(method, path))


@pytest.mark.parametrize(
    "path",
    [
        "/health",
        "/health?probe=readiness",
        "/agents/sessions?limit=25",
        "/agents/sessions/session-1/history?limit=50",
    ],
)
def test_uvicorn_access_filter_suppresses_only_routine_gets(path: str) -> None:
    assert not _UvicornAccessFilter().filter(_access_record("GET", path))


def test_uvicorn_access_filter_keeps_non_uvicorn_record_shapes() -> None:
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request to /health",
        args=(),
        exc_info=None,
    )

    assert _UvicornAccessFilter().filter(record)
