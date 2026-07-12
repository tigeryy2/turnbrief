from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


def now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class JobContext:
    id: int
    project_id: int
    session_id: int
    project_root: str
    profile: str
    source: str
    source_session_id: str
    epoch: int
    source_turn_id: str
    sequence: int
    publication_sequence: int
    prompt: str | None
    assistant_message: str | None
    permission_mode: str


@dataclass(frozen=True)
class JobLease(JobContext):
    attempt: int
    token: str


@dataclass(frozen=True)
class CompletionResult:
    accepted: bool
    is_latest: bool = False


JOB_CONTEXT_SQL = """SELECT j.id, p.id AS project_id, s.id AS session_id,
                            t.cwd AS project_root, p.profile, s.source,
                            s.source_session_id, s.epoch, t.source_turn_id, t.sequence,
                            j.publication_sequence, t.prompt, t.assistant_message,
                            t.permission_mode, j.attempt_count, j.lease_token
                     FROM jobs j
                     JOIN turns t ON t.id=j.turn_id
                     JOIN sessions s ON s.id=t.session_id
                     JOIN projects p ON p.id=s.project_id"""


class JobStoreMixin:
    def pending_jobs(self) -> list[int]:
        timestamp = now()
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT id FROM jobs
                   WHERE status IN ('pending', 'retry') AND available_at <= ? ORDER BY id""",
                (timestamp,),
            ).fetchall()
            return [int(row["id"]) for row in rows]

    @staticmethod
    def _context(row: sqlite3.Row) -> JobContext:
        return JobContext(**{key: row[key] for key in JobContext.__dataclass_fields__})

    @staticmethod
    def _lease(row: sqlite3.Row) -> JobLease:
        values = {key: row[key] for key in JobContext.__dataclass_fields__}
        return JobLease(
            **values,
            attempt=int(row["attempt_count"]),
            token=str(row["lease_token"]),
        )

    @staticmethod
    def _recover_expired(connection: sqlite3.Connection, timestamp: str) -> None:
        expired = connection.execute(
            """SELECT id, attempt_count FROM jobs
               WHERE status='running' AND lease_until < ?""",
            (timestamp,),
        ).fetchall()
        for row in expired:
            connection.execute(
                """UPDATE attempts SET finished_at=?, outcome='abandoned', error='Lease expired'
                   WHERE job_id=? AND number=? AND finished_at IS NULL""",
                (timestamp, row["id"], row["attempt_count"]),
            )
        connection.execute(
            """UPDATE jobs SET status='pending', lease_until=NULL, lease_token=NULL, updated_at=?
               WHERE status='running' AND lease_until < ?""",
            (timestamp, timestamp),
        )

    def _claim(
        self,
        connection: sqlite3.Connection,
        job_id: int,
        timeout_seconds: int,
        timestamp: str,
    ) -> JobLease | None:
        lease_until = (datetime.now(UTC) + timedelta(seconds=timeout_seconds + 120)).isoformat()
        token = uuid.uuid4().hex
        result = connection.execute(
            """UPDATE jobs SET status='running', attempt_count=attempt_count+1,
                 lease_until=?, lease_token=?, updated_at=?
               WHERE id=? AND status IN ('pending', 'retry') AND available_at <= ?""",
            (lease_until, token, timestamp, job_id, timestamp),
        )
        if result.rowcount == 0:
            return None
        row = connection.execute(f"{JOB_CONTEXT_SQL} WHERE j.id=?", (job_id,)).fetchone()
        assert row is not None
        connection.execute(
            "INSERT INTO attempts(job_id, number, started_at) VALUES (?, ?, ?)",
            (job_id, row["attempt_count"], timestamp),
        )
        return self._lease(row)

    def claim_job(self, job_id: int, timeout_seconds: int) -> JobLease | None:
        timestamp = now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._recover_expired(connection, timestamp)
            return self._claim(connection, job_id, timeout_seconds, timestamp)

    def claim_jobs(self, timeout_seconds: int) -> list[JobLease]:
        timestamp = now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._recover_expired(connection, timestamp)
            rows = connection.execute(
                """SELECT id FROM jobs
                   WHERE status IN ('pending', 'retry') AND available_at <= ? ORDER BY id""",
                (timestamp,),
            ).fetchall()
            return [
                lease
                for row in rows
                if (lease := self._claim(connection, int(row["id"]), timeout_seconds, timestamp))
                is not None
            ]

    def leased_job(self, job_id: int, token: str) -> JobLease | None:
        with self.connect() as connection:
            row = connection.execute(
                f"{JOB_CONTEXT_SQL} WHERE j.id=? AND j.status='running' AND j.lease_token=?",
                (job_id, token),
            ).fetchone()
            return self._lease(row) if row else None

    def job_context(self, job_id: int) -> JobContext | None:
        with self.connect() as connection:
            row = connection.execute(f"{JOB_CONTEXT_SQL} WHERE j.id=?", (job_id,)).fetchone()
            return self._context(row) if row else None

    def history(self, job_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT t.session_id, t.sequence FROM jobs j JOIN turns t ON t.id=j.turn_id WHERE j.id=?",
                (job_id,),
            ).fetchone()
            if not row:
                return []
            turns = connection.execute(
                """SELECT id, source_turn_id, sequence, permission_mode, prompt, assistant_message
                   FROM turns WHERE session_id=? AND sequence<=? ORDER BY sequence""",
                (row["session_id"], row["sequence"]),
            ).fetchall()
            summaries = connection.execute(
                """SELECT turn_id, agent_type, summary FROM subagent_summaries
                   WHERE turn_id IN (SELECT id FROM turns WHERE session_id=? AND sequence<=?)""",
                (row["session_id"], row["sequence"]),
            ).fetchall()
            by_turn: dict[int, list[dict[str, Any]]] = {}
            for summary in summaries:
                by_turn.setdefault(int(summary["turn_id"]), []).append(
                    {"agent_type": summary["agent_type"], "summary": summary["summary"]}
                )
            return [
                {
                    key: turn[key]
                    for key in (
                        "source_turn_id",
                        "sequence",
                        "permission_mode",
                        "prompt",
                        "assistant_message",
                    )
                }
                | {"subagents": by_turn.get(int(turn["id"]), [])}
                for turn in turns
            ]

    def renew_lease(self, lease: JobLease, timeout_seconds: int) -> bool:
        lease_until = (datetime.now(UTC) + timedelta(seconds=timeout_seconds + 120)).isoformat()
        with self.connect() as connection:
            result = connection.execute(
                """UPDATE jobs SET lease_until=?, updated_at=?
                   WHERE id=? AND status='running' AND lease_token=?""",
                (lease_until, now(), lease.id, lease.token),
            )
            return result.rowcount == 1

    def retry(self, lease: JobLease, delay_seconds: int, error: str) -> bool:
        timestamp = now()
        available = (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()
        with self.connect() as connection:
            result = connection.execute(
                """UPDATE jobs SET status='retry', available_at=?, lease_until=NULL,
                     lease_token=NULL, error=?, updated_at=?
                   WHERE id=? AND status='running' AND lease_token=?""",
                (available, error, timestamp, lease.id, lease.token),
            )
            if result.rowcount == 0:
                return False
            connection.execute(
                """UPDATE attempts SET finished_at=?, outcome='retry', error=?
                   WHERE job_id=? AND number=? AND finished_at IS NULL""",
                (timestamp, error, lease.id, lease.attempt),
            )
            return True

    def _complete(
        self,
        lease: JobLease,
        status: str,
        report_path: str,
        error: str | None,
    ) -> CompletionResult:
        timestamp = now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT p.id AS project_id, p.published_sequence, j.publication_sequence
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                   WHERE j.id=? AND j.status='running' AND j.lease_token=?""",
                (lease.id, lease.token),
            ).fetchone()
            if not row:
                return CompletionResult(accepted=False)
            connection.execute(
                """UPDATE jobs SET status=?, report_path=?, lease_until=NULL, lease_token=NULL,
                     error=?, updated_at=? WHERE id=? AND lease_token=?""",
                (status, report_path, error, timestamp, lease.id, lease.token),
            )
            connection.execute(
                """UPDATE attempts SET finished_at=?, outcome=?, error=?
                   WHERE job_id=? AND number=? AND finished_at IS NULL""",
                (timestamp, status, error, lease.id, lease.attempt),
            )
            is_latest = int(row["publication_sequence"]) > int(row["published_sequence"])
            if not is_latest:
                return CompletionResult(accepted=True)
            connection.execute(
                """UPDATE projects SET latest_path=?, published_sequence=?, updated_at=? WHERE id=?""",
                (report_path, row["publication_sequence"], timestamp, row["project_id"]),
            )
            return CompletionResult(accepted=True, is_latest=True)

    def fail(self, lease: JobLease, error: str, report_path: str) -> CompletionResult:
        return self._complete(lease, "failed", report_path, error)

    def publish(self, lease: JobLease, report_path: str) -> CompletionResult:
        return self._complete(lease, "succeeded", report_path, None)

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
                          j.publication_sequence, t.sequence, t.source_turn_id, p.root, s.source
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id JOIN projects p ON p.id=s.project_id
                   ORDER BY j.id DESC"""
            ).fetchall()
            return [dict(row) for row in rows]

    def force_retry(self, job_id: int) -> bool:
        with self.connect() as connection:
            result = connection.execute(
                """UPDATE jobs SET status='pending', available_at=?, lease_until=NULL,
                     lease_token=NULL, error=NULL, updated_at=?
                   WHERE id=? AND status IN ('failed', 'retry')""",
                (now(), now(), job_id),
            )
            return result.rowcount > 0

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

    def session_reports(self, session_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT j.report_path, j.status, j.publication_sequence, t.sequence
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   WHERE t.session_id=? AND j.report_path IS NOT NULL
                   ORDER BY t.sequence""",
                (session_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def project_reports(self, project_id: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT j.report_path, j.status, j.publication_sequence, t.sequence,
                          s.id AS session_id
                   FROM jobs j JOIN turns t ON t.id=j.turn_id
                   JOIN sessions s ON s.id=t.session_id
                   WHERE s.project_id=? AND j.report_path IS NOT NULL
                   ORDER BY j.publication_sequence""",
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]
