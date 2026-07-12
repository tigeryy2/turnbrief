from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from turnbrief.adapters import HookEvent
from turnbrief.schema import SCHEMA


def now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class RecordResult:
    job_id: int | None = None
    duplicate: bool = False


@dataclass(frozen=True)
class JobContext:
    id: int
    project_id: int
    project_root: str
    profile: str
    source: str
    source_session_id: str
    epoch: int
    source_turn_id: str
    sequence: int
    prompt: str | None
    assistant_message: str | None
    permission_mode: str


class Store:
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
        os.chmod(self.path, 0o600)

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
        is_fallback = event.source_turn_id.startswith("fallback-")
        if is_fallback and event.event in {"Stop", "SubagentStop"}:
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
            cursor = connection.execute(
                """INSERT INTO jobs(turn_id, available_at, created_at, updated_at)
                   VALUES (?, ?, ?, ?)""",
                (turn_id, timestamp, timestamp, timestamp),
            )
            return RecordResult(job_id=int(cursor.lastrowid))

    def pending_jobs(self) -> list[int]:
        timestamp = now()
        with self.connect() as connection:
            connection.execute(
                """UPDATE jobs SET status='pending', lease_until=NULL, updated_at=?
                   WHERE status='running' AND lease_until < ?""",
                (timestamp, timestamp),
            )
            rows = connection.execute(
                """SELECT id FROM jobs
                   WHERE status IN ('pending', 'retry') AND available_at <= ? ORDER BY id""",
                (timestamp,),
            ).fetchall()
            return [int(row["id"]) for row in rows]

    def claim_job(self, job_id: int, timeout_seconds: int) -> JobContext | None:
        timestamp = now()
        lease = (datetime.now(UTC) + timedelta(seconds=timeout_seconds + 60)).isoformat()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            result = connection.execute(
                """UPDATE jobs SET status='running', attempt_count=attempt_count+1,
                     lease_until=?, updated_at=?
                   WHERE id=? AND status IN ('pending', 'retry') AND available_at <= ?""",
                (lease, timestamp, job_id, timestamp),
            )
            if result.rowcount == 0:
                return None
            row = connection.execute(
                """SELECT j.id, p.id AS project_id, t.cwd AS project_root, p.profile,
                          s.source, s.source_session_id, s.epoch, t.source_turn_id, t.sequence,
                          t.prompt, t.assistant_message, t.permission_mode, j.attempt_count
                   FROM jobs j
                   JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id
                   JOIN projects p ON p.id=s.project_id
                   WHERE j.id=?""",
                (job_id,),
            ).fetchone()
            assert row is not None
            connection.execute(
                "INSERT INTO attempts(job_id, number, started_at) VALUES (?, ?, ?)",
                (job_id, row["attempt_count"], timestamp),
            )
            return JobContext(**{key: row[key] for key in JobContext.__dataclass_fields__})

    def job_context(self, job_id: int) -> JobContext | None:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT j.id, p.id AS project_id, t.cwd AS project_root, p.profile,
                          s.source, s.source_session_id, s.epoch, t.source_turn_id, t.sequence,
                          t.prompt, t.assistant_message, t.permission_mode
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id
                   JOIN projects p ON p.id=s.project_id WHERE j.id=?""",
                (job_id,),
            ).fetchone()
            return (
                JobContext(**{key: row[key] for key in JobContext.__dataclass_fields__})
                if row
                else None
            )

    def history(self, job_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT t.session_id, t.sequence FROM jobs j JOIN turns t ON t.id=j.turn_id WHERE j.id=?",
                (job_id,),
            ).fetchone()
            if not row:
                return []
            turns = connection.execute(
                """SELECT source_turn_id, sequence, permission_mode, prompt, assistant_message
                   FROM turns WHERE session_id=? AND sequence<=? ORDER BY sequence""",
                (row["session_id"], row["sequence"]),
            ).fetchall()
            history = []
            for turn in turns:
                item = dict(turn)
                summaries = connection.execute(
                    """SELECT agent_type, summary FROM subagent_summaries
                       WHERE turn_id=(SELECT id FROM turns WHERE session_id=? AND source_turn_id=?)""",
                    (row["session_id"], turn["source_turn_id"]),
                ).fetchall()
                item["subagents"] = [dict(summary) for summary in summaries]
                history.append(item)
            return history

    def retry(self, job_id: int, delay_seconds: int, error: str) -> None:
        timestamp = now()
        available = (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()
        with self.connect() as connection:
            row = connection.execute(
                "SELECT attempt_count FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row:
                connection.execute(
                    """UPDATE attempts SET finished_at=?, outcome='retry', error=?
                       WHERE job_id=? AND number=?""",
                    (timestamp, error, job_id, row["attempt_count"]),
                )
            connection.execute(
                """UPDATE jobs SET status='retry', available_at=?, lease_until=NULL,
                     error=?, updated_at=? WHERE id=?""",
                (available, error, timestamp, job_id),
            )

    def fail(self, job_id: int, error: str, report_path: str | None = None) -> bool:
        timestamp = now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT j.attempt_count, p.id AS project_id, p.published_sequence, t.sequence
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                   WHERE j.id=?""",
                (job_id,),
            ).fetchone()
            if row:
                connection.execute(
                    """UPDATE attempts SET finished_at=?, outcome='failed', error=?
                       WHERE job_id=? AND number=?""",
                    (timestamp, error, job_id, row["attempt_count"]),
                )
            connection.execute(
                """UPDATE jobs SET status='failed', lease_until=NULL, error=?, report_path=?,
                     updated_at=? WHERE id=?""",
                (error, report_path, timestamp, job_id),
            )
            if not row or not report_path or job_id <= row["published_sequence"]:
                return False
            connection.execute(
                """UPDATE projects SET latest_path=?, published_sequence=?, updated_at=? WHERE id=?""",
                (report_path, job_id, timestamp, row["project_id"]),
            )
            return True

    def publish(self, job_id: int, report_path: str) -> bool:
        timestamp = now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT p.id AS project_id, p.published_sequence, t.sequence, j.attempt_count
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                   WHERE j.id=?""",
                (job_id,),
            ).fetchone()
            if not row:
                return False
            connection.execute(
                """UPDATE jobs SET status='succeeded', report_path=?, lease_until=NULL,
                     error=NULL, updated_at=? WHERE id=?""",
                (report_path, timestamp, job_id),
            )
            connection.execute(
                """UPDATE attempts SET finished_at=?, outcome='succeeded'
                   WHERE job_id=? AND number=?""",
                (timestamp, job_id, row["attempt_count"]),
            )
            if job_id <= row["published_sequence"]:
                return False
            connection.execute(
                """UPDATE projects SET latest_path=?, published_sequence=?, updated_at=? WHERE id=?""",
                (report_path, job_id, timestamp, row["project_id"]),
            )
            return True

    def project_latest(self, project_id: int) -> str | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT latest_path FROM projects WHERE id=?", (project_id,)
            ).fetchone()
            return row["latest_path"] if row else None

    def job_statuses(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT j.id, j.status, j.attempt_count, j.error, j.report_path,
                          t.sequence, t.source_turn_id, p.root, s.source
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                   ORDER BY j.id DESC"""
            ).fetchall()
            return [dict(row) for row in rows]

    def force_retry(self, job_id: int) -> bool:
        with self.connect() as connection:
            result = connection.execute(
                """UPDATE jobs SET status='pending', available_at=?, lease_until=NULL,
                     error=NULL, updated_at=? WHERE id=? AND status IN ('failed', 'retry')""",
                (now(), now(), job_id),
            )
            return result.rowcount > 0

    def attempt_count(self, job_id: int) -> int:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT attempt_count FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            return int(row["attempt_count"]) if row else 0

    def session_report_paths(
        self, source_session_id: str, project_id: int | None = None
    ) -> list[str]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT j.report_path FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id
                   WHERE s.source_session_id=? AND (? IS NULL OR s.project_id=?)
                     AND j.report_path IS NOT NULL ORDER BY s.epoch, t.sequence""",
                (source_session_id, project_id, project_id),
            ).fetchall()
            return [str(row["report_path"]) for row in rows]

    def delete_target(self, kind: str, identifier: str, project_id: int | None = None) -> list[str]:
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
            return [str(row["report_path"]) for row in rows if row["report_path"]]
