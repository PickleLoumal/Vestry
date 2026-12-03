"""Run-owned immutable reads shared by domain services and query execution."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class ReadFlight:
    task: asyncio.Task
    waiters: int = 0

    async def wait(self, cache, key, *, retain=lambda _result: True):
        """Share the in-flight result; only cache an accepted completion."""
        self.waiters += 1
        try:
            return await asyncio.shield(self.task)
        finally:
            self.waiters -= 1
            if not self.waiters and not self.task.done():
                self.task.cancel()
                # Detach before awaiting cancellation, so new callers can start.
                if cache.get(key) is self:
                    del cache[key]
                await asyncio.gather(self.task, return_exceptions=True)
            if (
                self.task.done()
                and cache.get(key) is self
                and (
                    self.task.cancelled()
                    or self.task.exception() is not None
                    or not retain(self.task.result())
                )
            ):
                del cache[key]


class QuerySession:
    def __init__(self, on_invalidate=lambda: None):
        self.reads = {}
        self.results = {}
        self.writers = 0
        self.versions = {}
        self.on_invalidate = on_invalidate

    def invalidate(self):
        self.reads.clear()
        self.on_invalidate()

    async def read(self, key, operation):
        if self.writers:
            return await operation(), False
        flight = self.reads.get(key)
        reused = flight is not None
        if flight is None:
            flight = ReadFlight(asyncio.create_task(operation()))
            self.reads[key] = flight
        return await flight.wait(self.reads, key), reused

    @contextmanager
    def writing(self):
        self.invalidate()
        self.writers += 1
        try:
            yield
        finally:
            self.writers -= 1
            self.invalidate()


_active_session = ContextVar("vql_query_session", default=None)
_active_writer = ContextVar("vql_query_writer", default=None)
_read_version = ContextVar("vql_read_version", default=None)


@contextmanager
def read_version_scope(version):
    """Key reusable reads by the database revision visible in their snapshot."""
    if active := _active_session.get():
        session, scope = active
        previous = session.versions.get(scope)
        if previous != version:
            for key in tuple(session.reads):
                if key[0] == scope and key[1] is not None and key[1] != version:
                    del session.reads[key]
            session.versions[scope] = version
    token = _read_version.set(version)
    try:
        yield
    finally:
        _read_version.reset(token)


@contextmanager
def query_session_scope(session=None, scope=None):
    """Use the caller's session, or own one for a standalone execution."""
    if session is None and _active_session.get() is not None:
        yield
        return
    token = _active_session.set(
        (session if session is not None else QuerySession(), scope)
    )
    try:
        yield
    finally:
        _active_session.reset(token)


async def read_source(identity, operation):
    active = _active_session.get()
    if active is None:
        return await operation(), False
    session, scope = active
    return await session.read((scope, _read_version.get(), identity), operation)


def remember_results(bundle):
    """Retain immutable results for subsequent calls in the same coding session."""
    if active := _active_session.get():
        session, scope = active
        for name in bundle["outputs"]:
            session.results[scope, bundle["items"][name]["result_id"]] = (bundle, name)
    return bundle


def result_in_session(result_id):
    if active := _active_session.get():
        session, scope = active
        if (scope, result_id) in session.results:
            return session.results[scope, result_id]
        if any(identity == result_id for _, identity in session.results):
            raise ValueError(
                f"Unknown VQL result_id {result_id!r} in this ledger scope"
            )
    return None


@contextmanager
def writing_scope():
    active = _active_session.get()
    if active is None or _active_writer.get() is active[0]:
        yield
    else:
        token = _active_writer.set(active[0])
        try:
            with active[0].writing():
                yield
        finally:
            _active_writer.reset(token)
