"""Paths and user settings. Everything the app stores lives under one visible data folder."""
from __future__ import annotations

import json
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import jobtypes

APP_NAME = "Werkstudent Finder"
TASK_NAME = "WerkstudentFinder-Refresh"


def resource_dir() -> Path:
    """Folder holding bundled files (profile.json, layout.tex); works from source and PyInstaller."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "app" / "data"
    return Path(__file__).resolve().parent / "data"


def default_data_dir() -> Path:
    # Visible in Explorer on purpose: generated documents live here and the app links to them.
    # Override with --data-dir (the scheduled task passes it explicitly).
    return Path.home() / "Documents" / "WerkstudentFinder"


@dataclass
class Settings:
    city: str = "Berlin"
    job_type: str = "werkstudent"   # werkstudent | internship | fulltime | any  (see app/jobtypes.py)
    radius_km: int = 50
    # The job board treats extra words as a narrow title filter ('Werkstudent Data' finds ~3 jobs,
    # 'Werkstudent' finds ~66), so search broadly and let the match score do the filtering.
    queries: list[str] = field(default_factory=lambda: ["Werkstudent", "Werkstudentin", "Working Student"])
    max_age_days: int = 30
    pages_per_query: int = 2
    page_size: int = 100
    top_n: int = 5                 # how many best jobs get tailored documents per run
    min_match: int = 40            # never tailor below this match percentage
    title_filter: str = r"werkstud|working[\s-]?student|student(?:isch|\*?in|\s+(?:assistant|worker|job))|hilfskraft"
    # Optional second source: public LinkedIn job listings. OFF by default: LinkedIn's terms forbid automated access
    # (see README). Turn it on in Settings only if you accept that risk. Finds many more English-language postings.
    use_linkedin: bool = False
    web_queries: list[str] = field(default_factory=lambda: [
        "Working Student", "Working Student Data", "Working Student AI", "Working Student Software",
        "Student Assistant Python", "Werkstudent"])
    web_pages: int = 2             # pages of 10 results per web query
    ai_review_ok: bool = False     # set once the user agreed that a review sends CV content to Anthropic
    schedule_every_days: int = 2
    schedule_time: str = "09:00"

    def apply_job_type(self, key: str) -> None:
        """Switch to a preset: replaces the search queries and the title filter with that type's defaults."""
        jt = jobtypes.get(key)
        self.job_type = jt.key
        self.queries = list(jt.queries)
        self.web_queries = list(jt.web_queries)
        self.title_filter = jt.title_filter

    @classmethod
    def load(cls, path: Path) -> "Settings":
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
                return cls(**known)
            except (OSError, ValueError, TypeError):
                pass
        return cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")


class Paths:
    def __init__(self, data_dir: Path | str | None = None):
        self.root = Path(data_dir) if data_dir else default_data_dir()
        self.settings = self.root / "settings.json"
        self.profile = self.root / "profile.json"
        self.db = self.root / "jobs.db"
        self.logs = self.root / "logs"
        self.applications = self.root / "Applications"
        self.lock = self.root / ".run.lock"

    def ensure(self) -> "Paths":
        for d in (self.root, self.logs, self.applications):
            d.mkdir(parents=True, exist_ok=True)
        if not self.profile.exists():  # first run: seed an editable copy
            shutil.copyfile(resource_dir() / "profile.json", self.profile)
        if not self.settings.exists():
            Settings().save(self.settings)
        return self
