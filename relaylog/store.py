"""SQLite storage for explicit task checkpoints and project setup notes."""

import json
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


_SCHEMA = """
CREATE TABLE IF NOT EXISTS checkpoints (
    id INTEGER PRIMARY KEY,
    project TEXT NOT NULL,
    task_key TEXT NOT NULL,
    task TEXT NOT NULL,
    done TEXT NOT NULL,
    next_step TEXT NOT NULL,
    source TEXT,
    refs TEXT NOT NULL,
    checkout TEXT NOT NULL,
    branch TEXT,
    head TEXT,
    dirty INTEGER,
    saved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS project_task_history ON checkpoints(project, task_key, id);
CREATE TABLE IF NOT EXISTS setup_notes (
    id INTEGER PRIMARY KEY,
    project TEXT NOT NULL,
    note TEXT NOT NULL,
    refs TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS project_setup_history ON setup_notes(project, id);
CREATE TABLE IF NOT EXISTS project_checkouts (
    project TEXT NOT NULL,
    checkout TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (project, checkout)
);
"""


def database_path() -> Path:
    if override := os.environ.get("RELAYLOG_HOME"):
        root = Path(override)
    elif os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "relaylog"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "relaylog"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "relaylog"
    return root.expanduser().resolve() / "relaylog.sqlite3"


@contextmanager
def database(path: Path, *, write: bool) -> Iterator[sqlite3.Connection]:
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=5)
    else:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", timeout=5, uri=True)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            if write:
                connection.executescript(_SCHEMA)
            yield connection
    finally:
        connection.close()


def latest_tasks(connection: sqlite3.Connection, project: str, query: str = "") -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT task, task_key FROM checkpoints WHERE id IN (
            SELECT MAX(id) FROM checkpoints WHERE project = ? AND instr(task_key, ?) > 0
            GROUP BY task_key
        ) ORDER BY id DESC LIMIT 6""",
        (project, query),
    ).fetchall()


def tasks_matching_evidence(connection: sqlite3.Connection, project: str, query: str) -> list[sqlite3.Row]:
    words = query.split()

    def contains_words(done: str, next_step: str, refs: str) -> bool:
        evidence = "\n".join((done, next_step, *json.loads(refs))).casefold()
        return all(word in evidence for word in words)

    connection.create_function("relaylog_matches_evidence", 3, contains_words, deterministic=True)
    return connection.execute(
        """SELECT task, task_key FROM checkpoints WHERE id IN (
            SELECT MAX(id) FROM checkpoints WHERE project = ? GROUP BY task_key
        ) AND relaylog_matches_evidence(done, next_step, refs)
        ORDER BY id DESC LIMIT 6""",
        (project,),
    ).fetchall()


def task_history(
    connection: sqlite3.Connection, project: str, task: str, limit: int, before: int | None = None
) -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT * FROM checkpoints WHERE project = ? AND task_key = ?
        AND id <= ? ORDER BY id DESC LIMIT ?""",
        (project, task, before - 1 if before is not None else 2**63 - 1, limit),
    ).fetchall()


def recent_setup(
    connection: sqlite3.Connection, project: str, limit: int, before: int | None = None
) -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT id, note, refs, saved_at FROM setup_notes WHERE project = ?
        AND id <= ? ORDER BY id DESC LIMIT ?""",
        (project, before - 1 if before is not None else 2**63 - 1, limit),
    ).fetchall()


def remember_checkout(connection: sqlite3.Connection, project: str, checkout: Path, seen_at: str) -> None:
    connection.execute(
        """INSERT INTO project_checkouts (project, checkout, seen_at) VALUES (?, ?, ?)
        ON CONFLICT (project, checkout) DO UPDATE SET seen_at = excluded.seen_at""",
        (project, str(checkout), seen_at),
    )


def known_checkouts(connection: sqlite3.Connection, project: str, limit: int = 8) -> list[Path]:
    # Databases created by v0.1 have checkpoint paths but no enrollment table.
    has_registry = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'project_checkouts'"
    ).fetchone()
    if has_registry:
        rows = connection.execute(
            """SELECT checkout FROM (
                SELECT checkout, seen_at FROM project_checkouts WHERE project = ?
                UNION ALL SELECT checkout, saved_at FROM checkpoints WHERE project = ?
            ) GROUP BY checkout ORDER BY MAX(seen_at) DESC, checkout LIMIT ?""",
            (project, project, limit),
        )
    else:
        rows = connection.execute(
            """SELECT checkout FROM checkpoints WHERE project = ?
            GROUP BY checkout ORDER BY MAX(id) DESC LIMIT ?""",
            (project, limit),
        )
    return [Path(row["checkout"]) for row in rows]
