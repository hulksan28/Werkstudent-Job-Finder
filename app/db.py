"""SQLite storage. A fresh connection per call keeps GUI thread, worker thread and scheduler safe."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT, title TEXT, company TEXT, location TEXT,
    distance_km REAL, posted TEXT, url TEXT, description TEXT,
    first_seen TEXT, last_seen TEXT, active INTEGER DEFAULT 1,
    match INTEGER, match_json TEXT, scored_with TEXT,
    status TEXT DEFAULT 'new',          -- see STATUSES
    docs_dir TEXT, resume_pdf TEXT, letter_pdf TEXT, docs_state TEXT DEFAULT '',  -- '' | pdf | tex-only | error
    profile_hash TEXT, tailored_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started TEXT, finished TEXT, fetched INTEGER, new_jobs INTEGER, tailored INTEGER, error TEXT, trigger TEXT
);
"""


# (key, label, group). Groups drive the list filter in the GUI.
STATUSES = [
    ("new", "New", "todo"), ("tailored", "Documents ready", "todo"),
    ("applied", "Applied", "open"), ("no_response", "No response yet", "open"),
    ("acknowledged", "Received / in review", "open"), ("interview", "Interview", "open"), ("offer", "Offer", "open"),
    ("rejected", "Rejected", "closed"), ("withdrawn", "Withdrawn", "closed"), ("dismissed", "Dismissed", "closed"),
]
STATUS_LABEL = {k: label for k, label, _ in STATUSES}
STATUS_GROUP = {k: g for k, _, g in STATUSES}
_MIGRATIONS = {"language": "TEXT DEFAULT ''", "status_updated": "TEXT", "applied_at": "TEXT", "note": "TEXT DEFAULT ''"}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Path):
        self.path = Path(path)
        with self.conn() as c:
            c.executescript(SCHEMA)
            have = {r["name"] for r in c.execute("PRAGMA table_info(jobs)")}
            for col, decl in _MIGRATIONS.items():  # upgrade databases created by older versions
                if col not in have:
                    c.execute(f"ALTER TABLE jobs ADD COLUMN {col} {decl}")

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- jobs
    def get(self, job_id: str):
        with self.conn() as c:
            return c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def upsert_seen(self, job: dict) -> bool:
        """Insert or refresh a job seen in the latest fetch. Returns True if it is new."""
        t = now()
        with self.conn() as c:
            row = c.execute("SELECT id, description FROM jobs WHERE id=?", (job["id"],)).fetchone()
            if row is None:
                c.execute(
                    "INSERT INTO jobs (id, source, title, company, location, distance_km, posted, url, description, "
                    "first_seen, last_seen, active) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)",
                    (job["id"], job["source"], job["title"], job["company"], job["location"], job["distance_km"],
                     job["posted"], job["url"], job.get("description", ""), t, t))
                return True
            c.execute("UPDATE jobs SET last_seen=?, active=1, distance_km=?, posted=?, title=?, company=?, location=? "
                      "WHERE id=?", (t, job["distance_km"], job["posted"], job["title"], job["company"],
                                     job["location"], job["id"]))
            if job.get("description") and not row["description"]:
                c.execute("UPDATE jobs SET description=? WHERE id=?", (job["description"], job["id"]))
            return False

    def mark_inactive_except(self, seen_ids: list[str]) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET active=0")
            if seen_ids:
                marks = ",".join("?" * len(seen_ids))
                c.execute(f"UPDATE jobs SET active=1 WHERE id IN ({marks})", seen_ids)

    def set_description(self, job_id: str, text: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET description=? WHERE id=?", (text, job_id))

    def save_score(self, job_id: str, percent: int, detail: dict, profile_hash: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET match=?, match_json=?, scored_with=? WHERE id=?",
                      (percent, json.dumps(detail, ensure_ascii=False), profile_hash, job_id))

    def save_docs(self, job_id: str, docs_dir: str, resume: str, letter: str, state: str, profile_hash: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET docs_dir=?, resume_pdf=?, letter_pdf=?, docs_state=?, profile_hash=?, "
                      "tailored_at=?, status=CASE WHEN status IN ('new','tailored') THEN 'tailored' ELSE status END "
                      "WHERE id=?", (docs_dir, resume, letter, state, profile_hash, now(), job_id))

    def set_status(self, job_id: str, status: str, note: str | None = None) -> None:
        """Record the application's progress. `note` (if given) replaces the job's note."""
        if status not in STATUS_LABEL:
            raise ValueError(f"unknown status: {status}")
        t = now()
        with self.conn() as c:
            c.execute("UPDATE jobs SET status=?, status_updated=?, "
                      "applied_at=CASE WHEN applied_at IS NULL AND ? IN ('applied','no_response','acknowledged','interview',"
                      "'offer','rejected') THEN ? ELSE applied_at END WHERE id=?", (status, t, status, t, job_id))
            if note is not None:
                c.execute("UPDATE jobs SET note=? WHERE id=?", (note, job_id))

    def set_note(self, job_id: str, note: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET note=? WHERE id=?", (note, job_id))

    def all_jobs_missing_language(self):
        with self.conn() as c:
            return c.execute("SELECT id, title, description FROM jobs WHERE description<>'' AND COALESCE(language,'')=''").fetchall()

    def set_language(self, job_id: str, language: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE jobs SET language=? WHERE id=?", (language, job_id))

    def all_jobs(self, only_active: bool = True, group: str = "all", english_only: bool = False):
        """group: all (not closed) | todo | open | closed. Applied jobs stay listed even after the posting expires."""
        q, args = "SELECT * FROM jobs WHERE 1=1", []
        keys = lambda g: [k for k, grp in STATUS_GROUP.items() if grp == g]  # noqa: E731
        if group == "all":
            wanted = keys("todo") + keys("open")
        else:
            wanted = keys(group)
        q += f" AND status IN ({','.join('?' * len(wanted))})"
        args += wanted
        if only_active:
            q += " AND (active=1 OR docs_state<>'' OR status IN (" + ",".join("?" * len(keys("open"))) + "))"
            args += keys("open")
        if english_only:
            q += " AND language IN ('en','both')"
        q += " ORDER BY COALESCE(match,0) DESC, last_seen DESC"
        with self.conn() as c:
            return c.execute(q, args).fetchall()

    def needing_score(self, profile_hash: str):
        with self.conn() as c:
            return c.execute("SELECT * FROM jobs WHERE description<>'' AND (scored_with IS NULL OR scored_with<>?)",
                             (profile_hash,)).fetchall()

    def tailor_candidates(self, min_match: int, limit: int, profile_hash: str):
        """Of the overall top-N active jobs, those that still lack up-to-date documents.

        'Top N' is overall, not 'N more per run': once the best jobs have documents, later runs only
        tailor newcomers that enter the top N (or everything again if the profile changed).
        """
        with self.conn() as c:
            top = c.execute(
                "SELECT * FROM jobs WHERE active=1 AND status IN ('new','tailored') AND match>=? "
                "ORDER BY match DESC, last_seen DESC LIMIT ?", (min_match, limit)).fetchall()
        return [r for r in top if (r["docs_state"] or "") in ("", "error", "tex-only") or r["profile_hash"] != profile_hash]

    # ---- runs
    def start_run(self, trigger: str) -> int:
        with self.conn() as c:
            cur = c.execute("INSERT INTO runs (started, trigger) VALUES (?,?)", (now(), trigger))
            return cur.lastrowid

    def finish_run(self, run_id: int, fetched: int, new_jobs: int, tailored: int, error: str = "") -> None:
        with self.conn() as c:
            c.execute("UPDATE runs SET finished=?, fetched=?, new_jobs=?, tailored=?, error=? WHERE id=?",
                      (now(), fetched, new_jobs, tailored, error, run_id))

    def last_run(self):
        with self.conn() as c:
            return c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
