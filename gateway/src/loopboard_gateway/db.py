"""The only module that touches D1. It works with the Workers binding and with the sqlite stand-in of the tests."""


def _py(x):
    return x.to_py() if hasattr(x, "to_py") else x


def _get(x, key):
    x = _py(x)
    return x.get(key) if isinstance(x, dict) else getattr(x, key, None)


class Moved(Exception):
    """Another request changed the source since it was read. Nothing was written: read again and start over."""


class Repo:
    def __init__(self, db):
        self.db = db
        self.written = 0  # rows written as D1 bills them, for the measurement

    def _bind(self, sql, args):
        s = self.db.prepare(sql)
        return s.bind(*args) if args else s

    async def _batch(self, stmts) -> list:
        got = _py(await self.db.batch([self._bind(sql, args) for sql, args in stmts]))
        for r in got:
            self.written += _get(_get(r, "meta"), "rows_written") or 0
        return got

    async def read(self, *stmts) -> list[list[dict]]:
        """The rows of each select, all from one moment: a D1 batch is a transaction."""
        return [[dict(row) for row in _py(_get(r, "results"))] for r in await self._batch(stmts)]

    async def write(self, stmts) -> list[int]:
        """All statements or none. Returns how many rows each changed."""
        try:
            return [_get(_get(r, "meta"), "changes") or 0 for r in await self._batch(stmts)]
        except Exception as e:
            if "gateway: source moved" in str(e):
                raise Moved from None
            raise
