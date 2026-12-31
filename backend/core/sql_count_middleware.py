"""Evidence-only middleware that records SQL statements per HTTP request."""

from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_sql_count: ContextVar[int] = ContextVar("sql_count", default=0)
_listening = False


def _count_sql(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ARG001
    _sql_count.set(_sql_count.get() + 1)


def install_sql_counter() -> None:
    global _listening
    if _listening:
        return
    event.listen(Engine, "before_cursor_execute", _count_sql)
    _listening = True


class SqlCountMiddleware(BaseHTTPMiddleware):
    """Attach X-SQL-Count so Stage 7 can record per-search query totals."""

    async def dispatch(self, request: Request, call_next) -> Response:
        token = _sql_count.set(0)
        try:
            response = await call_next(request)
            response.headers["X-SQL-Count"] = str(_sql_count.get())
            return response
        finally:
            _sql_count.reset(token)
