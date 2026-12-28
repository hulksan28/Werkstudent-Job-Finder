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
    args = ap.parse_args(argv)
    paths = Paths(args.data_dir).ensure()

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
