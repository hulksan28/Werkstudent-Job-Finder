"""Entry point.  GUI by default;  --run-once performs one headless refresh (used by the scheduler)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import Paths
from .pipeline import AlreadyRunning, file_logger, run_once


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="WerkstudentFinder")
    ap.add_argument("--run-once", action="store_true", help="fetch, score and tailor once, then exit")
    ap.add_argument("--scheduled", action="store_true", help="marks the run as started by the Task Scheduler")
    ap.add_argument("--data-dir", type=Path, help="override the data folder (default: Documents\\WerkstudentFinder)")
    ap.add_argument("--install-schedule", action="store_true", help="create the every-N-days Windows scheduled task")
    ap.add_argument("--remove-schedule", action="store_true", help="delete the scheduled task")
    ap.add_argument("--where", action="store_true", help="show the data folder, profile and search settings")
    ap.add_argument("--list", nargs="?", const="all", choices=("all", "todo", "open", "closed"), help="list jobs, best match first")
    ap.add_argument("--limit", type=int, default=20, help="how many jobs --list shows (default 20)")
    ap.add_argument("--show", metavar="ID", help="show one job: posting, match, documents folder")
    ap.add_argument("--set-status", nargs=2, metavar=("ID", "STATUS"), help="e.g. applied, interview, rejected")
    ap.add_argument("--note", help="note to store together with --set-status")
    ap.add_argument("--compile", metavar="ID", help="rebuild a job's PDFs after editing its .tex files, and protect them")
    args = ap.parse_args(argv)
    paths = Paths(args.data_dir).ensure()

    if args.where or args.list or args.show or args.set_status or args.compile:
        from . import cli
        if args.where:
            return cli.where(paths)
        if args.list:
            return cli.list_jobs(paths, args.list, args.limit)
        if args.show:
            return cli.show(paths, args.show)
        if args.set_status:
            return cli.set_status(paths, *args.set_status, args.note)
        return cli.compile_job(paths, args.compile)

    if args.install_schedule or args.remove_schedule:
        from . import scheduler
        from .config import Settings
        s = Settings.load(paths.settings)
        ok, msg = (scheduler.install(s.schedule_every_days, s.schedule_time, paths.root)
                   if args.install_schedule else scheduler.remove())
        _say(msg)
        return 0 if ok else 1

    if args.run_once:
        echo = _say if sys.stdout else None
        try:
            result = run_once(paths, file_logger(paths, echo), trigger="scheduled" if args.scheduled else "manual")
        except AlreadyRunning as e:
            _say(str(e))
            return 0
        return 1 if result["error"] else 0

    from .gui import launch
    launch(paths)
    return 0


def _say(msg: str) -> None:
    if sys.stdout:
        print(msg)


if __name__ == "__main__":
    sys.exit(main())
