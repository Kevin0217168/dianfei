"""SQLite 数据库访问层。

表结构(所有表都用 kind 区分计量类型:elec=电,water=水):
  meter_snapshots - 每次采集的原始读数快照(审计 + 容错)
  usage_records   - 用量明细(由相邻快照的 used_amp 差值得到)
  token_store     - 当前有效的 access/refresh token
  collect_log     - 采集日志

v1 的库只有电费且用量列名为 usage_kwh,init_db() 会自动迁移成 v2。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from config import settings

_lock = threading.RLock()

#: 默认计量类型(仅电费的老库数据都归到这里)
DEFAULT_KIND = "elec"

_SCHEMA_SNAPSHOTS = """
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL DEFAULT 'elec',
    ts         INTEGER NOT NULL,
    all_amp    REAL NOT NULL,
    used_amp   REAL NOT NULL,
    surplus    REAL NOT NULL,
    raw_json   TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(kind, ts)
"""

_SCHEMA_USAGE = """
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    kind   TEXT NOT NULL DEFAULT 'elec',
    ts     INTEGER NOT NULL,
    usage  REAL NOT NULL,
    cost   REAL NOT NULL,
    UNIQUE(kind, ts)
"""

_SCHEMA_LOG = """
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL DEFAULT 'elec',
    ts         INTEGER NOT NULL,
    status     TEXT NOT NULL,
    message    TEXT,
    surplus    REAL,
    used_amp   REAL,
    usage      REAL,
    cost       REAL,
    created_at TEXT DEFAULT (datetime('now','localtime'))
"""


def _ensure_dir() -> None:
    Path(settings.DB_PATH).parent.mkdir(parents=True, exist_ok=True)


def get_conn() -> sqlite3.Connection:
    _ensure_dir()
    conn = sqlite3.connect(settings.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _expr(cols: set[str], name: str, default: str = "NULL") -> str:
    """旧库可能缺列,生成带回退值的 SELECT 表达式。"""
    return f'"{name}"' if name in cols else default


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """v1(只有电费,用量列名 usage_kwh)→ v2(多 kind)。

    幂等:表里已有 kind 列就跳过。迁移后把原数据整体归入 elec。
    """
    cols = _columns(conn, "meter_snapshots")
    if "kind" not in cols:
        conn.executescript(
            f"""
            BEGIN;
            DROP TABLE IF EXISTS meter_snapshots_v1;
            ALTER TABLE meter_snapshots RENAME TO meter_snapshots_v1;
            CREATE TABLE meter_snapshots ({_SCHEMA_SNAPSHOTS});
            INSERT INTO meter_snapshots (id, kind, ts, all_amp, used_amp, surplus, raw_json, created_at)
            SELECT id, 'elec', ts,
                   {_expr(cols, "all_amp", "0")}, {_expr(cols, "used_amp", "0")},
                   {_expr(cols, "surplus", "0")}, {_expr(cols, "raw_json")},
                   {_expr(cols, "created_at", "datetime('now','localtime')")}
            FROM meter_snapshots_v1;
            DROP TABLE meter_snapshots_v1;
            COMMIT;
            """
        )

    cols = _columns(conn, "usage_records")
    if not {"kind", "usage"} <= cols:
        usage_expr = _expr(cols, "usage", _expr(cols, "usage_kwh", "0"))
        kind_expr = _expr(cols, "kind", "'elec'")
        conn.executescript(
            f"""
            BEGIN;
            DROP TABLE IF EXISTS usage_records_v1;
            ALTER TABLE usage_records RENAME TO usage_records_v1;
            CREATE TABLE usage_records ({_SCHEMA_USAGE});
            INSERT INTO usage_records (id, kind, ts, usage, cost)
            SELECT id, {kind_expr}, ts, {usage_expr},
                   {_expr(cols, "cost", "0")}
            FROM usage_records_v1;
            DROP TABLE usage_records_v1;
            COMMIT;
            """
        )

    cols = _columns(conn, "collect_log")
    if not {"kind", "usage"} <= cols:
        usage_expr = _expr(cols, "usage", _expr(cols, "usage_kwh", "NULL"))
        kind_expr = _expr(cols, "kind", "'elec'")
        conn.executescript(
            f"""
            BEGIN;
            DROP TABLE IF EXISTS collect_log_v1;
            ALTER TABLE collect_log RENAME TO collect_log_v1;
            CREATE TABLE collect_log ({_SCHEMA_LOG});
            INSERT INTO collect_log (id, kind, ts, status, message, surplus, used_amp, usage, cost, created_at)
            SELECT id, {kind_expr}, ts, status, message,
                   {_expr(cols, "surplus")}, {_expr(cols, "used_amp")},
                   {usage_expr}, {_expr(cols, "cost")},
                   {_expr(cols, "created_at", "datetime('now','localtime')")}
            FROM collect_log_v1;
            DROP TABLE collect_log_v1;
            COMMIT;
            """
        )


def init_db() -> None:
    with _lock, get_conn() as conn:
        conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS meter_snapshots ({_SCHEMA_SNAPSHOTS});

            CREATE TABLE IF NOT EXISTS usage_records ({_SCHEMA_USAGE});

            CREATE TABLE IF NOT EXISTS token_store (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                access_token  TEXT NOT NULL,
                refresh_token TEXT,
                expires_at    INTEGER NOT NULL,
                updated_at    TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS collect_log ({_SCHEMA_LOG});
            """
        )
        _migrate_v2(conn)


# ---------- 快照 ----------

def insert_snapshot(kind: str, ts: int, all_amp: float, used_amp: float,
                    surplus: float, raw: dict) -> bool:
    with _lock, get_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO meter_snapshots "
            "(kind, ts, all_amp, used_amp, surplus, raw_json) VALUES (?, ?, ?, ?, ?, ?)",
            (kind, ts, all_amp, used_amp, surplus, json.dumps(raw, ensure_ascii=False)),
        )
        return cur.rowcount > 0


def latest_snapshot(kind: str = DEFAULT_KIND) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM meter_snapshots WHERE kind = ? ORDER BY ts DESC LIMIT 1",
            (kind,),
        ).fetchone()


def get_snapshot(kind: str, ts: int) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM meter_snapshots WHERE kind = ? AND ts = ?", (kind, ts)
        ).fetchone()


def latest_snapshot_prev(kind: str, ts: int) -> Optional[sqlite3.Row]:
    """返回严格早于 ts 的最新一条快照(用于计算差值)。"""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM meter_snapshots WHERE kind = ? AND ts < ? ORDER BY ts DESC LIMIT 1",
            (kind, ts),
        ).fetchone()


# ---------- 用量记录 ----------

def insert_usage(kind: str, ts: int, usage: float, cost: float) -> bool:
    with _lock, get_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO usage_records (kind, ts, usage, cost) VALUES (?, ?, ?, ?)",
            (kind, ts, usage, cost),
        )
        return cur.rowcount > 0



# ---------- token ----------

def save_token(access_token: str, refresh_token: str, expires_at: int) -> None:
    with _lock, get_conn() as conn:
        conn.execute(
            "INSERT INTO token_store (access_token, refresh_token, expires_at) VALUES (?, ?, ?)",
            (access_token, refresh_token, expires_at),
        )


def latest_token() -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM token_store ORDER BY id DESC LIMIT 1"
        ).fetchone()


# ---------- 日志 ----------

def log_collect(kind: str, ts: int, status: str, message: str = "",
                surplus: Optional[float] = None,
                used_amp: Optional[float] = None,
                usage: Optional[float] = None,
                cost: Optional[float] = None) -> None:
    """记录采集日志,可选附带本次读数的结构化信息。"""
    with _lock, get_conn() as conn:
        conn.execute(
            "INSERT INTO collect_log "
            "(kind, ts, status, message, surplus, used_amp, usage, cost) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, ts, status, message, surplus, used_amp, usage, cost),
        )


def recent_logs(limit: int = 50, kind: Optional[str] = None) -> list[sqlite3.Row]:
    with get_conn() as conn:
        if kind is None:
            return conn.execute(
                "SELECT * FROM collect_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return conn.execute(
            "SELECT * FROM collect_log WHERE kind = ? ORDER BY id DESC LIMIT ?",
            (kind, limit),
        ).fetchall()



# ---------- 聚合查询 ----------

def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def usage_hourly(day: str, kind: str = DEFAULT_KIND) -> list[dict[str, Any]]:
    """某天(YYYY-MM-DD)按小时聚合的用量与费用。"""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT strftime('%H', ts, 'unixepoch', 'localtime') AS hour,
                   ROUND(SUM(usage), 3) AS usage,
                   ROUND(SUM(cost), 3) AS cost
            FROM usage_records
            WHERE kind = ?
              AND strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') = ?
            GROUP BY hour ORDER BY hour
            """,
            (kind, day),
        ).fetchall()
    return _rows_to_dicts(rows)


def usage_daily(month: str, kind: str = DEFAULT_KIND) -> list[dict[str, Any]]:
    """某月(YYYY-MM)按天聚合。"""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') AS day,
                   ROUND(SUM(usage), 3) AS usage,
                   ROUND(SUM(cost), 3) AS cost
            FROM usage_records
            WHERE kind = ?
              AND strftime('%Y-%m', ts, 'unixepoch', 'localtime') = ?
            GROUP BY day ORDER BY day
            """,
            (kind, month),
        ).fetchall()
    return _rows_to_dicts(rows)


def usage_monthly(kind: str = DEFAULT_KIND) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT strftime('%Y-%m', ts, 'unixepoch', 'localtime') AS month,
                   ROUND(SUM(usage), 3) AS usage,
                   ROUND(SUM(cost), 3) AS cost
            FROM usage_records
            WHERE kind = ?
            GROUP BY month ORDER BY month
            """,
            (kind,),
        ).fetchall()
    return _rows_to_dicts(rows)


def usage_range(start: str, end: str, kind: str = DEFAULT_KIND) -> dict[str, Any]:
    """指定日期区间(含首尾)内的总用量与费用,日期按本地时区计算。"""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT ROUND(COALESCE(SUM(usage), 0), 3) AS usage,
                   ROUND(COALESCE(SUM(cost), 0), 3) AS cost,
                   COUNT(*) AS records
            FROM usage_records
            WHERE kind = ?
              AND strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') BETWEEN ? AND ?
            """,
            (kind, start, end),
        ).fetchone()
    return dict(row)


def summary_today(kind: str = DEFAULT_KIND) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT ROUND(COALESCE(SUM(usage), 0), 3) AS usage,
                   ROUND(COALESCE(SUM(cost), 0), 3) AS cost
            FROM usage_records
            WHERE kind = ?
              AND strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') = date('now', 'localtime')
            """,
            (kind,),
        ).fetchone()
    return dict(row)


def summary_month(kind: str = DEFAULT_KIND) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT ROUND(COALESCE(SUM(usage), 0), 3) AS usage,
                   ROUND(COALESCE(SUM(cost), 0), 3) AS cost
            FROM usage_records
            WHERE kind = ?
              AND strftime('%Y-%m', ts, 'unixepoch', 'localtime') = strftime('%Y-%m', 'now', 'localtime')
            """,
            (kind,),
        ).fetchone()
    return dict(row)


def summary_total(kind: str = DEFAULT_KIND) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT ROUND(COALESCE(SUM(usage), 0), 3) AS usage,
                   ROUND(COALESCE(SUM(cost), 0), 3) AS cost
            FROM usage_records
            WHERE kind = ?
            """,
            (kind,),
        ).fetchone()
    return dict(row)

