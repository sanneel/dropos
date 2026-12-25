"""Which shop the current request or background step is working for.

Set from the signed session token, or by a loop that walks the shops one by one.
Database helpers read it, so a query on shop data without it fails loudly."""

from contextlib import contextmanager
from contextvars import ContextVar

OWNER_WORKSPACE = 1

_current: ContextVar[int | None] = ContextVar("workspace_id", default=None)


class NoWorkspace(RuntimeError):
    pass


def current_workspace() -> int:
    ws = _current.get()
    if ws is None:
        raise NoWorkspace("No workspace is set for this operation")
    return ws


def is_owner_workspace() -> bool:
    return _current.get() == OWNER_WORKSPACE


@contextmanager
def use_workspace(workspace_id: int):
    token = _current.set(int(workspace_id))
    try:
        yield
    finally:
        _current.reset(token)
