"""Logs as JSON, without message text, tokens or addresses with secrets in them."""

import logging
import re
import sys
import traceback

from pythonjsonlogger import jsonlogger

_SECRET = re.compile(r"(?i)((?:access_token|client_secret|fb_exchange_token|refresh_token|verify_token|signed_request|code|token|key|password|secret)"
                     r"[\"']?\s*[=:]\s*[\"']?)[^\s&\"',}]{6,}")
_BEARER = re.compile(r"(?i)\b(bearer\s+)[\w.\-]{12,}")


def hide_secrets(text: str) -> str:
    return _BEARER.sub(r"\1***", _SECRET.sub(r"\1***", text))


class _Formatter(jsonlogger.JsonFormatter):
    def format(self, record):
        record.__dict__.pop("color_message", None)
        return hide_secrets(super().format(record))

    def formatException(self, exc_info):
        """Where it happened and the type of error. The error's own words can quote what a customer wrote."""
        lines, exc, seen = [], exc_info[1], set()
        while exc is not None and id(exc) not in seen:
            seen.add(id(exc))
            lines.insert(0, "".join(traceback.format_tb(exc.__traceback__)) + type(exc).__name__)
            exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
        return "\n".join(lines)


class _NoQuery(logging.Filter):
    """The access log keeps the path only: Meta sends login codes and the verify token in the query."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, version, status = record.args
            record.args = (client, method, str(path).split("?")[0], version, status)
        return True


def setup() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [handler]
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.filters[:] = [_NoQuery()]
    # httpx logs full request addresses, and Meta takes tokens as query parameters
    logging.getLogger("httpx").setLevel(logging.WARNING)
