"""One full refresh: fetch -> score -> tailor the best jobs -> keep documents ready."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import sources
from .config import Paths, Settings
from .db import DB
from .matching import Vocabulary, profile_hash, score_job
from .tailor import write_documents

Log = Callable[[str], None]
KEEP_MARKER = ".keep"  # create this file in a job folder to protect hand-edited documents


class AlreadyRunning(RuntimeError):
    pass


class RunLock:
    """File lock so a scheduled run and a manual run never overlap. A stale lock (>2 h) is ignored."""

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        if self.path.exists() and time.time() - self.path.stat().st_mtime < 7200:
            raise AlreadyRunning("A refresh is already running.")
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        return self

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except OSError:
            pass


def file_logger(paths: Paths, echo: Log | None = None) -> Log:
    logfile = paths.logs / f"{datetime.now():%Y-%m}.log"

    def log(msg: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
        with open(logfile, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if echo:
            echo(msg)
    return log


def load_profile(paths: Paths) -> dict:
    return json.loads(paths.profile.read_text(encoding="utf-8"))


def run_once(paths: Paths, log: Log, trigger: str = "manual", fetch=None) -> dict:
    """`fetch` is injectable for tests; defaults to the live sources."""
    paths.ensure()
    settings = Settings.load(paths.settings)
    profile = load_profile(paths)
    phash = profile_hash(profile, settings.job_type)
    vocab = Vocabulary(profile)
    db = DB(paths.db)
    fetch = fetch or sources.fetch_jobs

    with RunLock(paths.lock):
        run_id = db.start_run(trigger)
        fetched = new_jobs = tailored = 0
        error = ""
        try:
            log(f"Fetching jobs near {settings.city} (radius {settings.radius_km} km) ...")
            jobs = fetch(settings, log)
            fetched = len(jobs)
            by_src = {}
            for j in jobs:
                by_src[j["source"]] = by_src.get(j["source"], 0) + 1
            log(f"Found {fetched} postings ({', '.join(f'{n} from {k}' for k, n in sorted(by_src.items())) or 'none'}).")
            seen = []
            for j in jobs:
                seen.append(j["id"])
                if db.upsert_seen(j):
                    new_jobs += 1
            db.mark_inactive_except(seen)

            # descriptions are needed for scoring; fetch only those we do not have yet
            todo = [j for j in jobs if not (db.get(j["id"])["description"])]
            log(f"Loading {len(todo)} job descriptions ...")
            skip_sources: set[str] = set()
            for i, j in enumerate(todo, 1):
                if j["source"] in skip_sources:
                    continue
                try:
                    db.set_description(j["id"], sources.fetch_description(j))
                except sources.RateLimited as e:
                    log(f"  {e}; remaining {j['source']} descriptions will load on the next run.")
                    skip_sources.add(j["source"])
                except sources.SourceError as e:
                    log(f"  description failed for {j['title'][:40]}: {e}")
                time.sleep(0.25)
            for row in db.all_jobs_missing_language():
                db.set_language(row["id"], sources.detect_language(f"{row['title']} {row['description']}"))

            rescored = 0
            for row in db.needing_score(phash):
                res = score_job(dict(row), vocab, settings.job_type)
                db.save_score(row["id"], res.percent, res.to_dict(), phash)
                rescored += 1
            log(f"Scored {rescored} jobs.")

            for row in db.tailor_candidates(settings.min_match, settings.top_n, phash):
                job = dict(row)
                if row["docs_dir"] and row["docs_state"] == "pdf" and (Path(row["docs_dir"]) / KEEP_MARKER).exists():
                    continue  # the user edited these documents by hand: never overwrite them
                match = json.loads(row["match_json"])
                log(f"Tailoring documents: {job['match']}%  {job['company']} - {job['title']}")
                out = write_documents(paths.applications, profile, job, match, existing=row["docs_dir"], log=log,
                                       job_type=settings.job_type)
                db.save_docs(job["id"], out["dir"], out["resume"], out["letter"], out["state"], phash)
                tailored += 1 if out["state"] == "pdf" else 0
            log(f"Done: {new_jobs} new, {tailored} document sets ready.")
        except Exception as e:  # noqa: BLE001 - reported to the user, never crash the scheduler
            error = f"{type(e).__name__}: {e}"
            log(f"ERROR: {error}")
        finally:
            db.finish_run(run_id, fetched, new_jobs, tailored, error)
    return {"fetched": fetched, "new": new_jobs, "tailored": tailored, "error": error}
