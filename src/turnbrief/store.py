from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from turnbrief.adapters import HookEvent
from turnbrief.jobs import JobStoreMixin, now
from turnbrief.schema import SCHEMA


@dataclass(frozen=True)
class RecordResult:
    job_id: int | None = None
    duplicate: bool = False


@dataclass(frozen=True)
class DeletionResult:
    kind: str
    project_ids: tuple[int, ...]
    report_paths: tuple[str, ...]


class Store(JobStoreMixin):
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(SCHEMA)
            connection.execute("BEGIN IMMEDIATE")
            self._migrate(connection)
        os.chmod(self.path, 0o600)

    @staticmethod
    def _migrate(connection: sqlite3.Connection) -> None:
        project_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(projects)").fetchall()
        }
        if "next_publication_sequence" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN next_publication_sequence INTEGER NOT NULL DEFAULT 0"
            )
        job_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "publication_sequence" not in job_columns:
            connection.execute(
                "ALTER TABLE jobs ADD COLUMN publication_sequence INTEGER NOT NULL DEFAULT 0"
            )
        if "lease_token" not in job_columns:
            connection.execute("ALTER TABLE jobs ADD COLUMN lease_token TEXT")
        connection.execute("UPDATE jobs SET publication_sequence=id WHERE publication_sequence=0")
        connection.execute(
            """UPDATE projects SET next_publication_sequence=MAX(
                 next_publication_sequence,
                 COALESCE((SELECT MAX(j.publication_sequence) FROM jobs j
                           JOIN turns t ON t.id=j.turn_id
                           JOIN sessions s ON s.id=t.session_id
                           WHERE s.project_id=projects.id), 0),
                 published_sequence)"""
        )

    def enable_project(self, root: str, identity: str, profile: str) -> int:
        timestamp = now()
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO projects(root, identity, profile, enabled, created_at, updated_at)
                   VALUES (?, ?, ?, 1, ?, ?)
                   ON CONFLICT(identity) DO UPDATE SET
                     root=excluded.root, profile=excluded.profile, enabled=1, updated_at=excluded.updated_at""",
                (root, identity, profile, timestamp, timestamp),
            )
            row = connection.execute(
                "SELECT id FROM projects WHERE identity=?", (identity,)
            ).fetchone()
            assert row is not None
            return int(row["id"])

    def disable_project(self, identity: str) -> bool:
        with self.connect() as connection:
            result = connection.execute(
                "UPDATE projects SET enabled=0, updated_at=? WHERE identity=?",
                (now(), identity),
            )
            return result.rowcount > 0

    def find_project(self, identity: str) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM projects WHERE identity=? AND enabled=1", (identity,)
            ).fetchone()

    def projects(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM projects ORDER BY root").fetchall()
            return [dict(row) for row in rows]

    def _session_id(self, connection: sqlite3.Connection, project_id: int, event: HookEvent) -> int:
        timestamp = now()
        row = connection.execute(
            """SELECT id, epoch FROM sessions
               WHERE project_id=? AND source=? AND source_session_id=?
               ORDER BY epoch DESC LIMIT 1""",
            (project_id, event.source, event.source_session_id),
        ).fetchone()
        new_epoch = event.event == "SessionStart" and event.source_name == "clear"
        if row and not new_epoch:
            connection.execute(
                "UPDATE sessions SET updated_at=? WHERE id=?", (timestamp, row["id"])
            )
            return int(row["id"])
        epoch = int(row["epoch"]) + 1 if row else 1
        cursor = connection.execute(
            """INSERT INTO sessions(
                 project_id, source, source_session_id, epoch, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (project_id, event.source, event.source_session_id, epoch, timestamp, timestamp),
        )
        return int(cursor.lastrowid)

    def _turn_id(
        self, connection: sqlite3.Connection, session_id: int, event: HookEvent
    ) -> int | None:
        if event.turn_match == "latest_open":
            open_turn = connection.execute(
                """SELECT id FROM turns
                   WHERE session_id=? AND stop_recorded=0 ORDER BY sequence DESC LIMIT 1""",
                (session_id,),
            ).fetchone()
            if open_turn:
                return int(open_turn["id"])
            latest_turn = connection.execute(
                "SELECT id FROM turns WHERE session_id=? ORDER BY sequence DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            if latest_turn:
                return int(latest_turn["id"])
            if event.event == "SubagentStop":
                return None
        row = connection.execute(
            "SELECT id, stop_recorded FROM turns WHERE session_id=? AND source_turn_id=?",
            (session_id, event.source_turn_id),
        ).fetchone()
        if row and not (event.event == "UserPromptSubmit" and row["stop_recorded"]):
            return int(row["id"])
        sequence = int(
            connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next FROM turns WHERE session_id=?",
                (session_id,),
            ).fetchone()["next"]
        )
        timestamp = now()
        source_turn_id = event.source_turn_id
        if row:
            source_turn_id = f"{source_turn_id}-{sequence}"
        cursor = connection.execute(
            """INSERT INTO turns(
                 session_id, source_turn_id, sequence, cwd, permission_mode, prompt,
                 assistant_message, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id,
                source_turn_id,
                sequence,
                event.cwd,
                event.permission_mode,
                event.prompt,
                event.assistant_message,
                timestamp,
                timestamp,
            ),
        )
        return int(cursor.lastrowid)

    def record_event(
        self,
        project_id: int,
        event: HookEvent,
        redaction_counts: dict[str, int] | None = None,
    ) -> RecordResult:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session_id = self._session_id(connection, project_id, event)
            turn_id = (
                None
                if event.event == "SessionStart"
                else self._turn_id(connection, session_id, event)
            )
            payload = event.raw or {}
            connection.execute(
                """INSERT INTO events(
                     session_id, turn_id, event, payload_json, redaction_counts_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    turn_id,
                    event.event,
                    json.dumps(payload, sort_keys=True),
                    json.dumps(redaction_counts or {}, sort_keys=True),
                    now(),
                ),
            )
            if turn_id is None:
                return RecordResult()

            timestamp = now()
            if event.event == "UserPromptSubmit":
                connection.execute(
                    """UPDATE turns SET prompt=?, cwd=?, permission_mode=?, updated_at=? WHERE id=?""",
                    (event.prompt, event.cwd, event.permission_mode, timestamp, turn_id),
                )
                return RecordResult()
            if event.event == "SubagentStop":
                connection.execute(
                    """INSERT INTO subagent_summaries(
                         turn_id, agent_id, agent_type, summary, created_at
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (turn_id, event.agent_id, event.agent_type, event.assistant_message, timestamp),
                )
                return RecordResult()
            if event.event != "Stop":
                return RecordResult()

            recorded = connection.execute(
                "SELECT stop_recorded FROM turns WHERE id=?", (turn_id,)
            ).fetchone()
            assert recorded is not None
            if recorded["stop_recorded"]:
                return RecordResult(duplicate=True)
            connection.execute(
                """UPDATE turns SET stop_recorded=1, assistant_message=?, cwd=?, permission_mode=?, updated_at=?
                   WHERE id=?""",
                (event.assistant_message, event.cwd, event.permission_mode, timestamp, turn_id),
            )
            if event.permission_mode == "plan":
                return RecordResult()
            connection.execute(
                """UPDATE projects
                   SET next_publication_sequence=next_publication_sequence+1, updated_at=?
                   WHERE id=?""",
                (timestamp, project_id),
            )
            publication_sequence = int(
                connection.execute(
                    "SELECT next_publication_sequence FROM projects WHERE id=?", (project_id,)
                ).fetchone()["next_publication_sequence"]
            )
            cursor = connection.execute(
                """INSERT INTO jobs(
                     turn_id, publication_sequence, available_at, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?)""",
                (turn_id, publication_sequence, timestamp, timestamp, timestamp),
            )
            return RecordResult(job_id=int(cursor.lastrowid))

    def target_project_ids(
        self, kind: str, identifier: str, project_id: int | None = None
    ) -> list[int]:
        with self.connect() as connection:
            if kind == "turn":
                rows = connection.execute(
                    """SELECT DISTINCT s.project_id FROM turns t
                       JOIN sessions s ON s.id=t.session_id LEFT JOIN jobs j ON j.turn_id=t.id
                       WHERE (t.source_turn_id=? OR CAST(j.id AS TEXT)=?)
                         AND (? IS NULL OR s.project_id=?)""",
                    (identifier, identifier, project_id, project_id),
                ).fetchall()
            elif kind == "session":
                rows = connection.execute(
                    """SELECT DISTINCT project_id FROM sessions WHERE source_session_id=?
                       AND (? IS NULL OR project_id=?)""",
                    (identifier, project_id, project_id),
                ).fetchall()
            elif kind == "project":
                rows = connection.execute(
                    """SELECT id AS project_id FROM projects
                       WHERE root=? OR identity=? OR CAST(id AS TEXT)=?""",
                    (identifier, identifier, identifier),
                ).fetchall()
            else:
                raise ValueError(f"Unknown delete kind: {kind}")
            return [int(row["project_id"]) for row in rows]

    @staticmethod
    def _refresh_project_publication(
        connection: sqlite3.Connection, project_id: int, timestamp: str
    ) -> None:
        latest = connection.execute(
            """SELECT j.report_path, j.publication_sequence FROM jobs j
               JOIN turns t ON t.id=j.turn_id JOIN sessions s ON s.id=t.session_id
               WHERE s.project_id=? AND j.report_path IS NOT NULL
               ORDER BY j.publication_sequence DESC LIMIT 1""",
            (project_id,),
        ).fetchone()
        connection.execute(
            """UPDATE projects SET latest_path=?, published_sequence=?, updated_at=? WHERE id=?""",
            (
                latest["report_path"] if latest else None,
                int(latest["publication_sequence"]) if latest else 0,
                timestamp,
                project_id,
            ),
        )

    def delete_target(
        self, kind: str, identifier: str, project_id: int | None = None
    ) -> DeletionResult:
        project_ids = tuple(self.target_project_ids(kind, identifier, project_id))
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if kind == "turn":
                rows = connection.execute(
                    """SELECT j.report_path FROM jobs j JOIN turns t ON t.id=j.turn_id
                       JOIN sessions s ON s.id=t.session_id
                       WHERE (t.source_turn_id=? OR CAST(j.id AS TEXT)=?)
                         AND (? IS NULL OR s.project_id=?)""",
                    (identifier, identifier, project_id, project_id),
                ).fetchall()
                connection.execute(
                    """DELETE FROM events WHERE turn_id IN (
                         SELECT t.id FROM turns t JOIN sessions s ON s.id=t.session_id
                         LEFT JOIN jobs j ON j.turn_id=t.id
                         WHERE (t.source_turn_id=? OR CAST(j.id AS TEXT)=?)
                           AND (? IS NULL OR s.project_id=?))""",
                    (identifier, identifier, project_id, project_id),
                )
                connection.execute(
                    """DELETE FROM turns WHERE id IN (
                         SELECT t.id FROM turns t JOIN sessions s ON s.id=t.session_id
                         LEFT JOIN jobs j ON j.turn_id=t.id
                         WHERE (t.source_turn_id=? OR CAST(j.id AS TEXT)=?)
                           AND (? IS NULL OR s.project_id=?))""",
                    (identifier, identifier, project_id, project_id),
                )
            elif kind == "session":
                rows = connection.execute(
                    """SELECT j.report_path FROM jobs j JOIN turns t ON t.id=j.turn_id
                       JOIN sessions s ON s.id=t.session_id
                       WHERE s.source_session_id=? AND (? IS NULL OR s.project_id=?)""",
                    (identifier, project_id, project_id),
                ).fetchall()
                connection.execute(
                    """DELETE FROM sessions WHERE source_session_id=?
                       AND (? IS NULL OR project_id=?)""",
                    (identifier, project_id, project_id),
                )
            elif kind == "project":
                rows = connection.execute(
                    """SELECT j.report_path FROM jobs j JOIN turns t ON t.id=j.turn_id
                       JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                       WHERE p.root=? OR p.identity=? OR CAST(p.id AS TEXT)=?""",
                    (identifier, identifier, identifier),
                ).fetchall()
                connection.execute(
                    "DELETE FROM projects WHERE root=? OR identity=? OR CAST(id AS TEXT)=?",
                    (identifier, identifier, identifier),
                )
            else:
                raise ValueError(f"Unknown delete kind: {kind}")
            timestamp = now()
            for affected_project_id in project_ids:
                self._refresh_project_publication(connection, affected_project_id, timestamp)
            return DeletionResult(
                kind=kind,
                project_ids=project_ids,
                report_paths=tuple(str(row["report_path"]) for row in rows if row["report_path"]),
            )
