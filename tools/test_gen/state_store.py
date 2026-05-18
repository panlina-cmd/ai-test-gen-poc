"""SQLite-backed run state store.

One table `runs`, one row per run. JSON-typed columns store the
versioned ACs list and the refine history (so we can replay either).

The store is process-safe enough for the POC: SQLite handles concurrent
reads and short serialised writes by itself, and the FastAPI service
opens fresh connections per request.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_LOCAL_DEFAULT_DB_PATH = Path(__file__).parent / "state.db"


def _resolve_default_db_path() -> Path:
    """Resolve the default state.db location.

    In the container the ECS task definition sets ``STATE_DB_PATH`` to
    ``/app/data/state.db`` (an EFS-backed mount). Local dev keeps the
    historical path under ``tools/test_gen/`` so tests and developer
    workflows are unaffected when the env var is unset.
    """
    override = os.environ.get("STATE_DB_PATH")
    return Path(override) if override else _LOCAL_DEFAULT_DB_PATH


DEFAULT_DB_PATH = _resolve_default_db_path()

# Run lifecycle states. Order is not enforced by sqlite, only by the
# transition table inside the service layer.
VALID_STATUSES = {
    "extracted",     # Step 1 done; ACs awaiting confirm/retry
    "retrying",      # Step 1 re-running
    "confirmed",     # Step 2 done; Draft PR open
    "refining",      # /refine in flight
    "refined",       # /refine done; awaiting next /refine or /finalize
    "finalized",     # PR converted to Ready; refine locked
    "cancelled",     # terminal: PM cancelled the run
}


@dataclass
class RunState:
    """In-memory shape of a row in the `runs` table.

    Lists/dicts are stored as JSON in sqlite; this dataclass keeps the
    Python view canonical so callers don't juggle json.loads.
    """

    run_id: str
    status: str
    lark_doc_url: Optional[str] = None
    lark_doc_token: Optional[str] = None
    prd_title: Optional[str] = None
    prd_text: Optional[str] = None
    thread_id: Optional[str] = None
    requester: Optional[str] = None
    # acs_versions: list of {version:int, acs:[...], summary:str, warnings:[...], ts:iso}
    acs_versions: list[dict[str, Any]] = field(default_factory=list)
    acs_confirmed: bool = False
    github_pr_url: Optional[str] = None
    github_branch: Optional[str] = None
    github_pr_number: Optional[int] = None
    refine_count: int = 0
    refine_history: list[dict[str, Any]] = field(default_factory=list)
    current_files: list[dict[str, str]] = field(default_factory=list)
    filter_report: Optional[dict[str, Any]] = None
    skipped_acs: list[dict[str, Any]] = field(default_factory=list)
    ac_to_scenario_map: dict[str, list[str]] = field(default_factory=dict)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    # ── derived helpers ──────────────────────────────────────────────────

    @property
    def latest_acs(self) -> list[dict[str, Any]]:
        if not self.acs_versions:
            return []
        return self.acs_versions[-1].get("acs", [])

    @property
    def acs_version(self) -> int:
        return len(self.acs_versions)

    def to_public(self) -> dict[str, Any]:
        """Shape returned by GET /v1/runs/{id}."""
        return {
            "run_id": self.run_id,
            "status": self.status,
            "lark_doc_url": self.lark_doc_url,
            "prd_title": self.prd_title,
            "thread_id": self.thread_id,
            "requester": self.requester,
            "acs_version": self.acs_version,
            "acs": self.latest_acs,
            "acs_confirmed": self.acs_confirmed,
            "github_pr_url": self.github_pr_url,
            "github_branch": self.github_branch,
            "refine_count": self.refine_count,
            "refine_history": self.refine_history,
            "skipped_acs": self.skipped_acs,
            "ac_to_scenario_map": self.ac_to_scenario_map,
            "filter_report": self.filter_report,
            "current_files_count": len(self.current_files),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# ──────────────────────────── DB plumbing ─────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id              TEXT PRIMARY KEY,
    status              TEXT NOT NULL,
    lark_doc_url        TEXT,
    lark_doc_token      TEXT,
    prd_title           TEXT,
    prd_text            TEXT,
    thread_id           TEXT,
    requester           TEXT,
    acs_versions_json   TEXT NOT NULL DEFAULT '[]',
    acs_confirmed       INTEGER NOT NULL DEFAULT 0,
    github_pr_url       TEXT,
    github_branch       TEXT,
    github_pr_number    INTEGER,
    refine_count        INTEGER NOT NULL DEFAULT 0,
    refine_history_json TEXT NOT NULL DEFAULT '[]',
    current_files_json  TEXT NOT NULL DEFAULT '[]',
    filter_report_json  TEXT,
    skipped_acs_json    TEXT NOT NULL DEFAULT '[]',
    ac_to_scenario_map_json TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

-- One active run per Lark thread. Terminal runs (finalized/cancelled)
-- release the slot so a new extract can land in the same chat.
CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_active_thread
    ON runs (thread_id)
    WHERE thread_id IS NOT NULL
      AND status NOT IN ('finalized', 'cancelled');
"""

_TERMINAL_STATUSES = ("finalized", "cancelled")


class StateStore:
    """Thin SQLite wrapper.

    Each public method opens its own short-lived connection; that keeps
    the API thread-safe under FastAPI's default thread pool without us
    having to babysit cross-thread connection sharing.
    """

    def __init__(self, db_path: Optional[os.PathLike] = None):
        self.db_path = Path(db_path) if db_path else _resolve_default_db_path()
        self._init_lock = threading.Lock()
        self._init_schema()

    def _init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._init_lock, self._connect() as conn:
            conn.executescript(_SCHEMA)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        # check_same_thread=False: FastAPI dispatches handlers across threads.
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    # ── CRUD ─────────────────────────────────────────────────────────────

    def new_run_id(self) -> str:
        return f"run_{uuid.uuid4().hex[:12]}"

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def create(self, *, run_id: Optional[str] = None, **fields: Any) -> RunState:
        run_id = run_id or self.new_run_id()
        now = self._now_iso()
        state = RunState(
            run_id=run_id,
            status=fields.pop("status", "extracted"),
            created_at=now,
            updated_at=now,
            **fields,
        )
        self.upsert(state)
        return state

    def get(self, run_id: str) -> Optional[RunState]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return _row_to_state(row) if row else None

    def upsert(self, state: RunState) -> None:
        state.updated_at = self._now_iso()
        if not state.created_at:
            state.created_at = state.updated_at
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, status, lark_doc_url, lark_doc_token, prd_title,
                    prd_text, thread_id, requester,
                    acs_versions_json, acs_confirmed,
                    github_pr_url, github_branch, github_pr_number,
                    refine_count, refine_history_json, current_files_json,
                    filter_report_json, skipped_acs_json, ac_to_scenario_map_json,
                    created_at, updated_at
                ) VALUES (
                    :run_id, :status, :lark_doc_url, :lark_doc_token, :prd_title,
                    :prd_text, :thread_id, :requester,
                    :acs_versions_json, :acs_confirmed,
                    :github_pr_url, :github_branch, :github_pr_number,
                    :refine_count, :refine_history_json, :current_files_json,
                    :filter_report_json, :skipped_acs_json, :ac_to_scenario_map_json,
                    :created_at, :updated_at
                )
                ON CONFLICT(run_id) DO UPDATE SET
                    status              = excluded.status,
                    lark_doc_url        = excluded.lark_doc_url,
                    lark_doc_token      = excluded.lark_doc_token,
                    prd_title           = excluded.prd_title,
                    prd_text            = excluded.prd_text,
                    thread_id           = excluded.thread_id,
                    requester           = excluded.requester,
                    acs_versions_json   = excluded.acs_versions_json,
                    acs_confirmed       = excluded.acs_confirmed,
                    github_pr_url       = excluded.github_pr_url,
                    github_branch       = excluded.github_branch,
                    github_pr_number    = excluded.github_pr_number,
                    refine_count        = excluded.refine_count,
                    refine_history_json = excluded.refine_history_json,
                    current_files_json  = excluded.current_files_json,
                    filter_report_json  = excluded.filter_report_json,
                    skipped_acs_json    = excluded.skipped_acs_json,
                    ac_to_scenario_map_json = excluded.ac_to_scenario_map_json,
                    updated_at          = excluded.updated_at
                """,
                _state_to_row(state),
            )
            conn.commit()

    def append_acs_version(
        self,
        state: RunState,
        *,
        acs: list[dict[str, Any]],
        summary: str,
        warnings: list[str],
    ) -> None:
        state.acs_versions.append(
            {
                "version": state.acs_version + 1,
                "acs": acs,
                "summary": summary,
                "warnings": warnings,
                "ts": self._now_iso(),
            }
        )

    def delete_all(self) -> None:
        """Test-only helper. Wipes the table."""
        with self._connect() as conn:
            conn.execute("DELETE FROM runs")
            conn.commit()

    # ── thread → run mapping (used by the Lark Bot) ──────────────────────

    def find_active_run_by_thread(self, thread_id: str) -> Optional[RunState]:
        """Return the live run currently owning ``thread_id``, or None.

        "Live" = anything that isn't ``finalized`` or ``cancelled``.
        Cheap O(1) lookup thanks to ``idx_runs_active_thread``.
        """
        if not thread_id:
            return None
        placeholders = ",".join("?" * len(_TERMINAL_STATUSES))
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM runs
                WHERE thread_id = ?
                  AND status NOT IN ({placeholders})
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (thread_id, *_TERMINAL_STATUSES),
            ).fetchone()
        return _row_to_state(row) if row else None

    def find_active_run_by_requester(self, requester: str, chat_id: str = "") -> Optional[RunState]:
        """Fallback lookup: find the most recent active run started by *requester*.

        When a user sends a follow-up command as a new top-level message
        (instead of replying in the original thread), the thread_id won't
        match.  This provides a best-effort match so the user isn't forced
        to always reply in-thread.

        If *chat_id* is provided we prefer runs whose thread_id starts with
        a message in that chat, but since we don't store chat_id separately
        this just returns the user's most recent active run.
        """
        if not requester:
            return None
        placeholders = ",".join("?" * len(_TERMINAL_STATUSES))
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM runs
                WHERE requester = ?
                  AND status NOT IN ({placeholders})
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (requester, *_TERMINAL_STATUSES),
            ).fetchone()
        return _row_to_state(row) if row else None

    def release_thread(self, thread_id: str) -> None:
        """Hint that the thread no longer has an active run.

        Currently a no-op at the DB layer — the partial unique index keys
        off ``status`` so the slot is freed automatically once the row
        transitions to ``finalized`` or ``cancelled``. We expose this as
        an explicit verb so callers (and readers) document intent.
        """
        del thread_id  # nothing to do; method exists for clarity


# ──────────────────────────── row helpers ─────────────────────────────────

def _state_to_row(s: RunState) -> dict[str, Any]:
    d = asdict(s)
    return {
        "run_id": s.run_id,
        "status": s.status,
        "lark_doc_url": s.lark_doc_url,
        "lark_doc_token": s.lark_doc_token,
        "prd_title": s.prd_title,
        "prd_text": s.prd_text,
        "thread_id": s.thread_id,
        "requester": s.requester,
        "acs_versions_json": json.dumps(s.acs_versions),
        "acs_confirmed": 1 if s.acs_confirmed else 0,
        "github_pr_url": s.github_pr_url,
        "github_branch": s.github_branch,
        "github_pr_number": s.github_pr_number,
        "refine_count": s.refine_count,
        "refine_history_json": json.dumps(s.refine_history),
        "current_files_json": json.dumps(s.current_files),
        "filter_report_json": json.dumps(s.filter_report) if s.filter_report else None,
        "skipped_acs_json": json.dumps(s.skipped_acs),
        "ac_to_scenario_map_json": json.dumps(s.ac_to_scenario_map),
        "created_at": s.created_at,
        "updated_at": s.updated_at,
        "_unused": d,  # silence unused-var checks
    }


def _row_to_state(row: sqlite3.Row) -> RunState:
    return RunState(
        run_id=row["run_id"],
        status=row["status"],
        lark_doc_url=row["lark_doc_url"],
        lark_doc_token=row["lark_doc_token"],
        prd_title=row["prd_title"],
        prd_text=row["prd_text"],
        thread_id=row["thread_id"],
        requester=row["requester"],
        acs_versions=json.loads(row["acs_versions_json"] or "[]"),
        acs_confirmed=bool(row["acs_confirmed"]),
        github_pr_url=row["github_pr_url"],
        github_branch=row["github_branch"],
        github_pr_number=row["github_pr_number"],
        refine_count=row["refine_count"],
        refine_history=json.loads(row["refine_history_json"] or "[]"),
        current_files=json.loads(row["current_files_json"] or "[]"),
        filter_report=(
            json.loads(row["filter_report_json"]) if row["filter_report_json"] else None
        ),
        skipped_acs=json.loads(row["skipped_acs_json"] or "[]"),
        ac_to_scenario_map=json.loads(row["ac_to_scenario_map_json"] or "{}"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


if __name__ == "__main__":
    # Smoke: roundtrip a state object through a temp DB.
    tmp = Path(f"/tmp/state_store_smoke_{int(time.time())}.db")
    store = StateStore(tmp)
    s = store.create(prd_title="hello")
    store.append_acs_version(s, acs=[{"id": "AC1"}], summary="x", warnings=[])
    store.upsert(s)
    fetched = store.get(s.run_id)
    assert fetched and fetched.acs_version == 1
    print("ok", fetched.run_id, fetched.status, fetched.acs_version)
    tmp.unlink(missing_ok=True)
