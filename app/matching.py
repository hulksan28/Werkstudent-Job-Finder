"""Scores a job posting against the profile.

The result is a transparent heuristic percentage, NOT a statistical probability of getting hired.
Every part is returned so the GUI can show why a job ranks where it does.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from . import jobtypes

# ---------------------------------------------------------------- weights
W_SKILLS, W_TITLE, W_ROLE, W_DISTANCE, W_GERMAN = 0.35, 0.25, 0.15, 0.10, 0.15

_CORE_TITLE = re.compile(r"\bdata\b|daten|machine learning|\bml\b|\bki\b|\bai\b|k\u00fcnstliche|analytics|"
                         r"data science|\bllm|business intelligence|\bbi\b", re.I)
_SOFT_TITLE = re.compile(r"software|entwickl|informatik|developer|engineer|devops|python|\bit\b|digital|automat", re.I)
_STUDENT = re.compile(r"werkstud|working[\s-]?student|studentisch|student\*?in\b", re.I)
_INTERN = re.compile(r"hilfskraft|praktik|trainee|internship|\bintern\b", re.I)
_SENIOR = re.compile(r"\bsenior\b|\blead\b|principal|head of|leiter|\bstaff\b|architect", re.I)
_DEGREE_REQUIRED = re.compile(r"abgeschlossene[sn]?\s+(?:hoch)?studium|abgeschlossene[sn]?\s+ausbildung|"
                              r"completed (?:university )?degree|master'?s degree required|berufserfahrung von", re.I)


SCORING_VERSION = 3  # bump when scoring/detection rules change: forces a re-score (and re-tailor) of open jobs


def profile_hash(profile: dict, job_type: str = jobtypes.DEFAULT) -> str:
    """Changes with the profile, the scoring rules and the wanted job type, so any of them forces a re-score."""
    blob = json.dumps([SCORING_VERSION, jobtypes.get(job_type).key, profile], sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]


def _alias_regex(alias: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(alias) + r"(?![\w+#])", re.I)


def _normalise(text: str) -> str:
    return (text or "").replace("\u00a0", " ").replace("\u2011", "-").replace("\u2013", "-")


class Vocabulary:
    """Compiled skill / gap patterns for one profile."""

    def __init__(self, profile: dict):
        self.skills = [(s["name"], s.get("category", ""), int(s.get("weight", 1)),
                        [_alias_regex(a) for a in s.get("aliases", [])]) for s in profile["skills"]]
        self.gaps = [(g["key"], g["label"], [_alias_regex(a) for a in g["aliases"]]) for g in profile["gaps"]]
        self.german_rank = int(profile.get("german", {}).get("rank", 2))


# ---------------------------------------------------------------- German requirement
# "Deutsche" alone is not enough (Deutsche Bahn, Deutsche Bank): it must be followed/preceded by a language word.
_DE_WORD = re.compile(
    r"deutsch(?:kenntnisse|sprach\w*)|deutsch(?=[\s,;:.)/-]|$)|deutsche[nrms]?\s+(?:und\s+englische[nrms]?\s+)?sprach\w*|"
    r"deutsche[nrms]?\s+(?:und|/)\s+englische[nrms]?|englische[nrms]?\s+(?:und|/)\s+deutsche[nrms]?|\bgerman\b", re.I)
_Q_HIGH = re.compile(r"sehr gut|fl\u00fcssig|fliessend|fl\u00fcssig|verhandlungssicher|muttersprach|\bc1\b|\bc2\b|"
                     r"fluent|excellent|native|business[- ]fluent", re.I)
_Q_MID = re.compile(r"\bgut|\bb2\b|good|solid|fundierte?", re.I)
_Q_LOW = re.compile(r"grundkenntnis|grundlegend|basic|\bb1\b|\ba2\b|\ba1\b", re.I)


def required_german_rank(text: str) -> int:
    """0 = none mentioned, 2 = basic, 3 = good (B2), 4 = very good / fluent (C1+)."""
    text = _normalise(text)
    best = 0
    for m in _DE_WORD.finditer(text):
        before = text[max(0, m.start() - 28):m.start()]
        after = text[m.end():m.end() + 45]
        rank = 0
        for window in (before, after):
            if _Q_HIGH.search(window):
                rank = 4
            elif _Q_LOW.search(window):
                rank = 2
            elif _Q_MID.search(window):
                rank = 3
            if rank:
                break
        if not rank:
            rank = 3  # German is named as a requirement without a qualifier: assume a working level
        best = max(best, rank)
    return best


def german_fit(required: int, have: int) -> tuple[float, int | None]:
    """Returns (fit 0..1, optional cap on the final percentage).

    This is a judgement call: how much should a language requirement count against a job?
    Defaults are deliberately firm because 'sehr gute' German with A2 rarely gets past screening,
    but 'gute' German is treated as a risk rather than a blocker.
    Edit the numbers below to match your own risk appetite.
    """
    if required <= have or required <= 2:
        return 1.0, None
    gap = required - have
    if gap == 1:
        return 0.45, 70
    if gap == 2:
        return 0.10, 45
    return 0.0, 35


# ---------------------------------------------------------------- analysis
@dataclass
class Analysis:
    skills: dict[str, int] = field(default_factory=dict)       # profile skills found in text -> weight
    categories: dict[str, int] = field(default_factory=dict)   # category -> summed weight
    gaps: dict[str, str] = field(default_factory=dict)         # gap key -> label


def analyse_text(text: str, vocab: Vocabulary) -> Analysis:
    text = _normalise(text)
    a = Analysis()
    for name, cat, weight, patterns in vocab.skills:
        if patterns and any(p.search(text) for p in patterns):
            a.skills[name] = weight
            a.categories[cat] = a.categories.get(cat, 0) + weight
    for key, label, patterns in vocab.gaps:
        if any(p.search(text) for p in patterns):
            a.gaps[key] = label
    return a


def classify_cluster(title: str, analysis: Analysis) -> str:
    """Which document flavour fits: 'data', 'ai' or 'software'."""
    score = {"data": analysis.categories.get("Data", 0) * 1.0,
             "ai": analysis.categories.get("ML and AI", 0) * 1.2,
             "software": analysis.categories.get("Programming", 0) * 0.4 + analysis.categories.get("Cloud and Tools", 0) * 0.5}
    t = title.lower()
    if re.search(r"\bki\b|\bai\b|machine learning|llm|intelligen", t):
        score["ai"] += 6
    if re.search(r"\bdata\b|daten|analytics|\bbi\b|reporting", t):
        score["data"] += 6
    if re.search(r"software|entwickl|developer|devops|engineer", t):
        score["software"] += 4
    return max(score, key=lambda k: (score[k], k == "data"))


@dataclass
class MatchResult:
    percent: int
    parts: dict[str, float]
    matched_skills: list[str]
    gaps: dict[str, str]
    german_required: int
    cluster: str
    notes: list[str]

    def to_dict(self) -> dict:
        return {"percent": self.percent, "parts": self.parts, "matched_skills": self.matched_skills,
                "gaps": self.gaps, "german_required": self.german_required, "cluster": self.cluster,
                "notes": self.notes}


def _role_score(title: str, full: str, model: str, notes: list[str]) -> float:
    """How well the *kind* of position fits what the user is looking for (0..1); depends on the job-type preset."""
    if model == "student":
        if _STUDENT.search(title):
            return 1.0
        if _INTERN.search(title):
            return 0.5
        if _DEGREE_REQUIRED.search(full) and not _STUDENT.search(full):
            notes.append("Looks like it needs a completed degree, not a student.")
            return 0.1
        return 0.4
    if model == "internship":
        if _INTERN.search(title):
            return 1.0
        if _STUDENT.search(title):
            return 0.6
        if _DEGREE_REQUIRED.search(full) and not _STUDENT.search(full):
            notes.append("Looks like it needs a completed degree, not an internship.")
            return 0.1
        return 0.4
    if model == "regular":  # a proper job: student and intern posts are not what was asked for; senior posts are a stretch
        if _STUDENT.search(title) or _INTERN.search(title):
            notes.append("This is a student/intern position, but you are looking for a regular job.")
            return 0.15
        if _SENIOR.search(title):
            notes.append("Senior-level title: probably asks for more experience than a junior profile has.")
            return 0.5
        return 0.9
    return 0.7  # "any": the kind of position does not move the score


def score_job(job: dict, vocab: Vocabulary, job_type: str = jobtypes.DEFAULT) -> MatchResult:
    title = job.get("title") or ""
    desc = job.get("description") or ""
    full = f"{title}\n{desc}"
    a = analyse_text(full, vocab)
    notes: list[str] = []

    # skills: coverage of what the job asks for, scaled by depth so a single generic keyword cannot carry a job
    have = sum(a.skills.values())
    demanded = have + 2 * len(a.gaps)
    coverage = have / demanded if demanded else 0.0
    depth = min(1.0, have / 8.0)
    skills = 0.25 if demanded == 0 else coverage * (0.3 + 0.7 * depth)
    if demanded == 0:
        notes.append("No known skills found in the posting text.")

    # title relevance
    if _CORE_TITLE.search(title):
        title_s = 1.0
    elif _SOFT_TITLE.search(title):
        title_s = 0.6
    else:
        title_s = 0.15

    # role type (depends on the wanted job type)
    role = _role_score(title, full, jobtypes.get(job_type).role_model, notes)

    # distance
    d = job.get("distance_km")
    dist = 0.6 if d is None else max(0.0, 1.0 - float(d) / 150.0)

    # german
    req = required_german_rank(full)
    ger, cap = german_fit(req, vocab.german_rank)
    if req > vocab.german_rank:
        notes.append(f"Posting asks for German rank {req} (profile: {vocab.german_rank}).")

    # Content relevance gates the score: a nearby student job with no skill overlap must not look like a match.
    content = (W_SKILLS * skills + W_TITLE * title_s) / (W_SKILLS + W_TITLE)
    context = (W_ROLE * role + W_DISTANCE * dist + W_GERMAN * ger) / (W_ROLE + W_DISTANCE + W_GERMAN)
    raw = content * (0.4 + 0.6 * context)
    percent = int(round(100 * raw))
    # Hard limits become soft caps: capped jobs stay ordered by how good they would otherwise have been.
    caps = [c for c in (cap, 30 if role <= 0.1 else None, 35 if not a.skills else None) if c is not None]
    if caps:
        c = min(caps)
        percent = min(percent, int(round(c * (0.85 + 0.15 * raw))))
    if not a.skills:
        notes.append("No overlap with your skills was found, so the score is capped.")
    return MatchResult(
        percent=max(0, min(100, percent)),
        parts={"skills": round(skills, 2), "title": round(title_s, 2), "role": round(role, 2),
               "distance": round(dist, 2), "german": round(ger, 2)},
        matched_skills=sorted(a.skills, key=lambda k: -a.skills[k]),
        gaps=a.gaps, german_required=req, cluster=classify_cluster(title, a), notes=notes)
