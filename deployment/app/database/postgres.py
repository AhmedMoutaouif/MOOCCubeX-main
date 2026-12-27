"""PostgreSQL adapter for the application's fixed SQLite-style SQL statements."""
import os
import re
from datetime import date
from decimal import Decimal
from threading import Lock

import psycopg
from psycopg_pool import ConnectionPool


class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def rows(cursor):
    names = [col.name for col in cursor.description or ()]

    def convert(value):
        if isinstance(value, date):
            return str(value)
        if isinstance(value, Decimal):
            return float(value)
        return value

    return lambda values: Row(zip(names, map(convert, values)))


def translate(query, params):
    # Only internal SQL templates reach here. Values stay separately bound.
    sql = query.strip()
    pragma = re.fullmatch(r"PRAGMA table_info\((\w+)\)", sql)
    if pragma:
        return ("SELECT column_name AS name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s",
                (pragma[1],))
    sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
    sql = sql.replace("BOOLEAN DEFAULT 0", "INTEGER DEFAULT 0")
    sql = sql.replace("user_id GLOB 'U_[0-9]*'", "user_id ~ '^U_[0-9]'")
    if sql.startswith("INSERT OR IGNORE"):
        sql = sql.replace("INSERT OR IGNORE", "INSERT", 1) + " ON CONFLICT DO NOTHING"
    sql = sql.replace("substr(created_at,", "substr(created_at::text,")
    sql = sql.replace("strftime('%s', created_at)", "EXTRACT(EPOCH FROM created_at)")
    sql = sql.replace("strftime('%s', 'now') - strftime('%s', ?)",
                      "EXTRACT(EPOCH FROM (LOCALTIMESTAMP - ?::timestamp))")
    for days in (7, 14):
        sql = sql.replace(f"datetime('now', '-{days} day')",
                          f"LOCALTIMESTAMP - INTERVAL '{days} days'")
    if params is not None:
        sql = sql.replace("%", "%%").replace("?", "%s")
    return sql, params


class Cursor(psycopg.Cursor):
    def execute(self, query, params=None, **kwargs):
        return super().execute(*translate(query, params), **kwargs)

    def executemany(self, query, params_seq, **kwargs):
        return super().executemany(*translate(query, params_seq), **kwargs)


class Connection(psycopg.Connection):
    def close(self):
        if self.info.transaction_status in (psycopg.pq.TransactionStatus.INTRANS,
                                            psycopg.pq.TransactionStatus.INERROR):
            self.rollback()
        super().close()

    def executemany(self, query, params):
        return self.cursor().executemany(query, params)


_pool = None
_lock = Lock()


def configure(conn):
    with conn.transaction():
        conn.execute("SET search_path TO mooccubex")
        conn.execute("SET TIME ZONE 'UTC'")


def connect():
    global _pool
    with _lock:
        if _pool is None:
            url = os.environ["MOOCCUBEX_DATABASE_URL"].strip()
            if not url.startswith(("postgresql://", "postgres://")):
                raise ValueError("Invalid MOOCCUBEX_DATABASE_URL")
            options = psycopg.conninfo.conninfo_to_dict(url)
            if os.getenv("RENDER") and options.get("sslmode") not in ("require", "verify-ca", "verify-full"):
                raise ValueError("Set sslmode=require or stronger on Render")
            _pool = ConnectionPool(
                url, connection_class=Connection, min_size=0, max_size=6,
                close_returns=True, timeout=15, configure=configure,
                check=ConnectionPool.check_connection,
                kwargs=dict(row_factory=rows, cursor_factory=Cursor,
                            connect_timeout=8, prepare_threshold=None),
            )
    return _pool.getconn()
