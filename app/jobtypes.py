"""Job-type presets: what the user is looking for decides the search, the scoring of the role and the wording.

A preset only fills in *defaults* (search queries, title filter, job-board filters). The user can edit the
queries afterwards in Settings; the role-scoring model and the wording stay tied to the chosen type.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class JobType:
    key: str
    label: str
    queries: tuple[str, ...]                 # Arbeitsagentur search words
    web_queries: tuple[str, ...]             # LinkedIn search words (only used when that source is switched on)
    title_filter: str                        # regex a posting title must match; "" = accept every title
    role_model: str                          # how matching.score_job rates the kind of position
    target: str                              # fills {target} in profile text: "Seeking {target} in data science"
    api_params: dict = field(default_factory=dict)   # extra Arbeitsagentur filters (angebotsart, arbeitszeit)


PRESETS: dict[str, JobType] = {p.key: p for p in (
    JobType("werkstudent", "Working student (Werkstudent)",
            ("Werkstudent", "Werkstudentin", "Working Student"),
            ("Working Student", "Working Student Data", "Working Student AI", "Working Student Software",
             "Student Assistant Python", "Werkstudent"),
            r"werkstud|working[\s-]?student|student(?:isch|\*?in|\s+(?:assistant|worker|job))|hilfskraft",
            "student", "a Werkstudent role"),
    JobType("internship", "Internship / Praktikum",
            ("Praktikum", "Praktikant", "Internship"),
            ("Internship", "Internship Data", "Internship Software", "Praktikum"),
            r"praktik|internship|\bintern\b|trainee",
            "internship", "an internship", {"angebotsart": 34}),
    JobType("fulltime", "Full-time job",
            ("Data Engineer", "Data Scientist", "Software Engineer"),
            ("Data Engineer", "Data Scientist", "Machine Learning Engineer", "Software Engineer"),
            "", "regular", "a full-time role", {"angebotsart": 1, "arbeitszeit": "vz"}),
    JobType("any", "Any kind of job",
            ("Data", "Software"),
            ("Data", "Software"),
            "", "any", "a role", {}),
)}
DEFAULT = "werkstudent"


def get(key: str | None) -> JobType:
    """Unknown or missing keys fall back to the original Werkstudent behaviour."""
    return PRESETS.get(key or DEFAULT, PRESETS[DEFAULT])
