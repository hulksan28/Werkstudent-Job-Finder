"""Text commands for people and coding agents (Claude Code): look at jobs and update them without the window."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .config import Paths, Settings
from .db import DB, STATUS_LABEL
from .latex import compile_tex
from .matching import profile_hash
from .pipeline import KEEP_MARKER, load_profile

EXAMPLE_NAME = "Alex Example"


def _out(text: str) -> None:
    if sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8")   # piped output on Windows is not UTF-8 by default
        except (AttributeError, ValueError):
            pass
        print(text)


def where(paths: Paths) -> int:
    s, example = Settings.load(paths.settings), load_profile(paths)["personal"].get("name") == EXAMPLE_NAME
    _out(f"Data folder:  {paths.root}\nProfile:      {paths.profile}"
         + ("   <- STILL THE INVENTED EXAMPLE: fill in your own data first" if example else "")
         + f"\nSettings:     {paths.settings}\nDocuments:    {paths.applications}\n"
           f"Looking for:  {s.job_type} near {s.city} ({s.radius_km} km)\nSearch words: {', '.join(s.queries)}\n"
           f"LinkedIn:     {'on' if s.use_linkedin else 'off'}")
    return 0


def list_jobs(paths: Paths, group: str, limit: int) -> int:
    rows = DB(paths.db).all_jobs(group=group)
    for r in rows[:limit]:
        docs = "documents" if r["docs_dir"] else "-"
        _out(f"{r['id']} | {r['match'] if r['match'] is not None else '?'}% | {STATUS_LABEL.get(r['status'], r['status'])} | "
             f"{r['company']} | {r['title']} | {r['location']} | {r['language'] or '?'} | {docs}")
    _out(f"({min(limit, len(rows))} of {len(rows)} jobs; columns: id, match, status, company, title, location, language, documents)")
    return 0


def _job(paths: Paths, job_id: str):
    db = DB(paths.db)
    row = db.get(job_id)
    if not row:
        _out(f"No job with id {job_id!r}. Use --list to see the ids.")
    return db, row


def show(paths: Paths, job_id: str) -> int:
    _, r = _job(paths, job_id)
    if not r:
        return 1
    m = json.loads(r["match_json"]) if r["match_json"] else {}
    protected = bool(r["docs_dir"]) and (Path(r["docs_dir"]) / KEEP_MARKER).exists()
    _out(f"{r['title']}\n{r['company']} - {r['location']} - posted {r['posted']}\n{r['url']}\n"
         f"Status: {STATUS_LABEL.get(r['status'], r['status'])}   Note: {r['note'] or '-'}\n"
         f"Match: {m.get('percent', '?')}% (heuristic)   Skills: {', '.join(m.get('matched_skills', [])) or '-'}\n"
         f"Gaps: {', '.join(m.get('gaps', {}).values()) or '-'}   German asked (0-5): {m.get('german_required', '?')}\n"
         f"Documents: {r['docs_dir'] or 'none yet'}{'   (edited by hand, protected)' if protected else ''}\n"
         f"\n--- posting (written by the employer) ---\n{r['description'] or '(not loaded)'}")
    return 0


def set_status(paths: Paths, job_id: str, status: str, note: str | None) -> int:
    if status not in STATUS_LABEL:
        _out(f"Unknown status {status!r}. Choose one of: {', '.join(STATUS_LABEL)}")
        return 1
    db, r = _job(paths, job_id)
    if not r:
        return 1
    db.set_status(job_id, status, note=note)
    _out(f"{r['company']} - {r['title']}: {STATUS_LABEL[status]}")
    return 0


def compile_job(paths: Paths, job_id: str) -> int:
    """Rebuild a job's PDFs after its .tex files were edited, and protect them from automatic re-tailoring."""
    db, r = _job(paths, job_id)
    if not r:
        return 1
    folder = Path(r["docs_dir"] or "")
    resume, letter = (sorted(folder.glob(p)) if r["docs_dir"] else [] for p in ("Resume_*.tex", "CoverLetter_*.tex"))
    if not (resume and letter):
        _out("This job has no documents yet.")
        return 1
    (folder / KEEP_MARKER).touch()     # first: even if LaTeX fails, the edits must survive the next refresh
    good = True
    for tex in (resume[0], letter[0]):
        ok, pages, msg = compile_tex(tex)
        good = good and ok and pages == 1
        _out(f"{tex.with_suffix('.pdf').name}: " + (f"{pages} page(s)" + ("" if pages == 1 else "  <- should be 1 page")
                                                  if ok else f"FAILED: {msg}"))
        if not ok:
            return 1
    db.save_docs(job_id, str(folder), str(resume[0].with_suffix(".pdf")), str(letter[0].with_suffix(".pdf")), "pdf",
                 profile_hash(load_profile(paths), Settings.load(paths.settings).job_type))
    return 0 if good else 2
