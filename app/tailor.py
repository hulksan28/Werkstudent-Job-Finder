"""Builds a tailored resume and cover letter (LaTeX -> PDF) for one job.

Principle: nothing is invented. The engine only
  * selects and orders skills, bullets and projects that already exist in profile.json,
  * picks pre-written fit sentences from profile.json by keyword overlap,
  * adds fixed, honest "gap" sentences for requirements the profile does not cover.
"""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import date
from pathlib import Path

from . import jobtypes, review
from .config import resource_dir
from .latex import compile_tex

# ------------------------------------------------------------------ text safety
_REPL = {"\u2013": "--", "\u2014": "---", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
         "\u2026": "...", "\u2022": "-", "\u00a0": " ", "\u200b": ""}
_SPECIAL = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
            "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def safe_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "")
    for a, b in _REPL.items():
        s = s.replace(a, b)
    # T1 + utf8 handles Latin-1; drop anything else (emoji, CJK ...) so compilation cannot fail on it
    return "".join(ch for ch in s if ch == "\n" or " " <= ch <= "~" or "\u00a1" <= ch <= "\u00ff")


def tex(s: str) -> str:
    """Escape plain text for LaTeX. ' - ' becomes an en dash; '--' already in profile text is kept."""
    s = safe_text(s)
    out = "".join(_SPECIAL.get(ch, ch) for ch in s)
    return out.replace(" - ", " -- ")


def tex_keep_markup(s: str) -> str:
    """For profile strings that intentionally contain LaTeX such as \\textbf{...}."""
    return safe_text(s)


def slug(s: str, n: int = 40) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")
    return (s[:n]).strip("-") or "job"


# ------------------------------------------------------------------ selection
def _lower_tags(tags) -> set[str]:
    return {t.lower() for t in tags}


def _score(tags, wanted: set[str]) -> int:
    return len(_lower_tags(tags) & wanted)


_CLUSTER_TAGS = {"data": {"data analysis", "etl pipelines", "sql"},
                 "ai": {"machine learning", "llms", "generative ai"},
                 "software": {"python", "git"}}


def wanted_tags(match: dict) -> set[str]:
    """Skills the posting asked for, plus the topic words of its cluster (so an AI role favours LLM evidence)."""
    return {s.lower() for s in match["matched_skills"]} | _CLUSTER_TAGS[match["cluster"]]


def order_skills(profile: dict, match: dict, cap: int = 6) -> list[tuple[str, list[str]]]:
    matched = set(match["matched_skills"])
    cats: dict[str, list[dict]] = {}
    for s in profile["skills"]:
        cats.setdefault(s["category"], []).append(s)
    pref = {"data": ["Data", "Programming", "Libraries", "ML and AI", "Cloud and Tools"],
            "ai": ["ML and AI", "Programming", "Libraries", "Cloud and Tools", "Data"],
            "software": ["Programming", "Cloud and Tools", "Data", "Libraries", "ML and AI"]}[match["cluster"]]
    label = {"Data": "Data and Pipelines", "ML and AI": "Machine Learning and AI", "Cloud and Tools": "Cloud and Tools"}
    out = []
    for cat in pref + [c for c in cats if c not in pref]:
        if cat not in cats:
            continue
        items = sorted(cats[cat], key=lambda s: (s["name"] not in matched, -s["weight"]))
        out.append((label.get(cat, cat), [s["name"] for s in items][:max(cap, 5) if cat == "Programming" else cap]))
    return out


def pick_bullets(bullets: list[dict], wanted: set[str], k: int) -> list[str]:
    ranked = sorted(enumerate(bullets), key=lambda ib: (-_score(ib[1]["tags"], wanted), ib[0]))
    return [b["text"] for _, b in ranked[:k]]


def pick_projects(profile: dict, wanted: set[str], k: int) -> list[dict]:
    ranked = sorted(enumerate(profile["projects"]), key=lambda ip: (-_score(ip[1]["tags"], wanted), ip[0]))
    return [p for _, p in ranked[:k]]


# ------------------------------------------------------------------ resume
def _header(profile: dict, tagline: str) -> str:
    p = profile["personal"]
    return (
        "\\begin{center}\n"
        f"  {{\\LARGE\\bfseries {tex(p['name'])}}}\\\\[3pt]\n"
        f"  {{\\small {tex(tagline)}}}\\\\[1pt]\n"
        f"  {{\\small {tex(p['city'])} \\textbar{{}} {tex(p['phone'])} \\textbar{{}} "
        f"\\href{{mailto:{p['email']}}}{{{tex(p['email'])}}}}}\\\\[1pt]\n"
        f"  {{\\small \\href{{https://{p['linkedin']}}}{{{tex(p['linkedin'])}}} \\textbar{{}} "
        f"\\href{{https://{p['github']}}}{{{tex(p['github'])}}}}}\n"
        "\\end{center}\n\\vspace{-8pt}\n")


def _itemize(items: list[str]) -> str:
    if not items:
        return ""
    return "\\begin{itemize}\n" + "".join(f"  \\item {tex(t)}\n" for t in items) + "\\end{itemize}\n"


def _target(text: str, job_type: str) -> str:
    """Profile text may say 'Seeking {target} in ...'; it becomes 'a Werkstudent role', 'an internship', ... ."""
    return text.replace("{target}", jobtypes.get(job_type).target)


def build_resume(profile: dict, match: dict, level: int = 0, job_type: str = jobtypes.DEFAULT) -> str:
    """level 0 = full; higher levels trim content so the resume still fits on one page."""
    cluster = match["cluster"]
    wanted = wanted_tags(match)
    summ = profile["summary"]
    summary = _target(f"{summ['base']}. {summ['clusters'][cluster]}", job_type)

    skills = "".join(f"\\textbf{{{tex(cat)}:}} {tex(', '.join(names))}\\\\\n" for cat, names in order_skills(profile, match, cap=(6, 6, 5, 5)[min(level, 3)]))

    exp = ""
    for e in profile["experience"]:
        k = (5, 5, 4, 3)[min(level, 3)]
        exp += (f"\\entry{{{tex(e['company'])}}}{{{tex(e['place'])}}}{{{tex(e['role'])}}}{{{tex(e['dates'])}}}\n"
                + _itemize(pick_bullets(e["bullets"], wanted, k)))

    proj = ""
    nproj = 3 if level < 3 else 2
    for p in pick_projects(profile, wanted, nproj):
        k = (2, 2, 2, 1)[min(level, 3)]
        link = p.get("link", "")
        proj += (f"\\entry{{{tex(p['name'])}}}{{{tex(p['right'])}}}{{{tex(p['stack'])}}}{{{tex(link)}}}\n"
                 + _itemize(pick_bullets(p["bullets"], wanted, k)))

    pubs = sorted(profile["publications"], key=lambda p: -_score(p["tags"], wanted))
    pub_items = ([f"\\textbf{{{tex(p['title'])}}}, {tex(p['venue'])}" for p in pubs] if level < 1
                 else [f"{tex(p['title'])} ({tex(p['venue'].split('(')[0].strip())})" for p in pubs])
    pubs_tex = "\\section{Publications}\n\\begin{itemize}\n" + "".join(f"  \\item {x}\n" for x in pub_items) + "\\end{itemize}\n"

    edu = "\\section{Education}\n" + "".join(
        f"\\entry{{{tex(e['school'])}}}{{{tex(e['place'])}}}{{{tex(e['degree'])}}}{{{tex(e['dates'])}}}\n"
        for e in profile["education"])
    awards = ("\\section{Awards, Certifications \\& Languages}\n\\begin{itemize}\n"
              + "".join(f"  \\item {tex_keep_markup(a)}\n" for a in profile["awards"])
              + f"  \\item \\textbf{{Languages:}} {tex(profile['languages'])}\n\\end{{itemize}}\n")

    sec_exp = f"\\section{{Professional Experience}}\n{exp}"
    sec_proj = f"\\section{{Projects}}\n{proj}"
    body = [f"\\section{{Summary}}\n{tex(summary)}\n", f"\\section{{Technical Skills}}\n{skills}"]
    body += ([sec_proj, sec_exp] if cluster == "ai" else [sec_exp, sec_proj])
    body += [pubs_tex, edu, awards]
    return ("\\documentclass[10pt]{article}\n\\input{layout}\n\\begin{document}\n\n"
            + _header(profile, summ["taglines"][cluster]) + "\n".join(body) + "\n\\end{document}\n")


# ------------------------------------------------------------------ cover letter
def _fit_sentences(profile: dict, match: dict, n: int = 3) -> list[str]:
    wanted = wanted_tags(match)
    items = profile["fit_sentences"]
    ranked = sorted(enumerate(items), key=lambda it: (-_score(it[1]["tags"], wanted), it[0]))
    best = [it for _, it in ranked if _score(it["tags"], wanted) > 0][:n]
    if len(best) < n:
        default = {"data": [0, 1, 2], "ai": [3, 4, 5], "software": [0, 3, 4]}[match["cluster"]]
        for i in default:
            if len(best) >= n:
                break
            if items[i] not in best and i < len(items):
                best.append(items[i])
    return [b["text"] for b in best]


_GER_WORD = {3: "good", 4: "very good"}


def _background(profile: dict) -> str:
    """One sentence on who you are, from profile['letter']['background']; a plain fallback if it is missing."""
    text = (profile.get("letter") or {}).get("background")
    if text:
        return text
    edu = profile["education"][0]
    return f"I am studying for a {edu['degree']} at {edu['school']}."


def build_letter(profile: dict, job: dict, match: dict, job_type: str = jobtypes.DEFAULT) -> str:
    p = profile["personal"]
    cluster = match["cluster"]
    title, company = job["title"], job["company"]
    fits = _fit_sentences(profile, match)

    opening = f"I am applying for the position of {tex(title)} at {tex(company)}. {tex(_background(profile))}"
    focus = {"data": "Your work with data is where I want to apply and extend that experience.",
             "ai": "Applying machine learning and generative AI in practice is where I want to apply and extend that experience.",
             "software": "Building reliable software and data workflows is where I want to apply and extend that experience."}[cluster]
    para1 = f"{opening} {tex(focus)}"
    para2 = " ".join(tex(s) for s in fits)

    gap_defs = {g["key"]: g for g in profile["gaps"]}
    gap_sentences = []
    for key in list(match["gaps"])[:2]:
        g = gap_defs[key]
        gap_sentences.append(f"I want to be open that I have not yet worked with {g['label']} hands-on. {g['related']}")
    para_gap = " ".join(tex(s) for s in gap_sentences)

    req = match["german_required"]
    para_ger = ""
    if req > 0:
        lead = f"Your posting asks for {_GER_WORD[req]} German. " if req >= 3 and req > profile["german"]["rank"] else ""
        para_ger = tex(lead + profile["german"]["sentence"])

    text = f"{job.get('title','')} {job.get('description','')}"
    wants_transcript = bool(re.search(r"notenübersicht|notenuebersicht|zeugnis|transcript|leistungsübersicht", text, re.I))
    av = profile["availability"]  # optional per-type wording: {"by_type": {"fulltime": "..."}}
    avail = tex(_target((av.get("by_type") or {}).get(job_type) or av["sentence"], job_type))
    enclosures = "CV" + (", course and grade overview" if wants_transcript else "")

    paras = [para1, para2] + ([para_gap] if para_gap else []) + ([para_ger] if para_ger else [])
    verb = "are" if wants_transcript else "is"
    paras.append(f"{avail} My {tex(enclosures)} {verb} enclosed. "
                 "I would be glad to discuss how I can contribute to your team.")
    location = tex(job.get("location") or "")
    tagline = _target(profile["summary"]["taglines"][cluster], job_type)
    return (
        "\\documentclass[11pt]{article}\n\\input{layout}\n\\setlength{\\parskip}{7pt}\n\\begin{document}\n\n"
        + _header(profile, tagline)
        + f"\n{tex(company)}\\\\\nHiring Team\\\\\n{location}\n\\hfill {date.today().strftime('%d %B %Y').lstrip('0')}\n\n"
        + f"\\textbf{{Application: {tex(title)}}}\n\nDear Hiring Team,\n\n"
        + "\n\n".join(paras)
        + f"\n\nKind regards,\\\\[10pt]\n{tex(p['name'])}\n\n\\vspace{{4pt}}\n{{\\small Enclosures: {tex(enclosures)}}}\n\n\\end{{document}}\n")


# ------------------------------------------------------------------ orchestration
def job_folder(applications: Path, job: dict, existing: str | None) -> Path:
    if existing and Path(existing).exists():
        return Path(existing)
    short = re.sub(r"\D", "", job["id"])[-5:] or "x"
    name = f"{date.today():%Y-%m-%d}_{slug(job['company'], 28)}_{slug(job['title'], 36)}_{short}"
    folder = applications / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_documents(applications: Path, profile: dict, job: dict, match: dict, existing: str | None = None,
                    log=print, job_type: str = jobtypes.DEFAULT) -> dict:
    """Generate .tex and PDFs. Returns dict(dir, resume, letter, state) where state is pdf | tex-only | error."""
    folder = job_folder(applications, job, existing)
    shutil.copyfile(resource_dir() / "layout.tex", folder / "layout.tex")
    cs = slug(job["company"], 24)
    resume_tex, letter_tex = folder / f"Resume_{cs}.tex", folder / f"CoverLetter_{cs}.tex"

    (folder / "job.txt").write_text(
        f"{job['title']}\n{job['company']} - {job.get('location','')}\n{job.get('url','')}\n\n{job.get('description','')}\n",
        encoding="utf-8")
    (folder / "match.json").write_text(json.dumps(match, indent=2, ensure_ascii=False), encoding="utf-8")

    state, msgs = "pdf", []
    for level in range(4):  # shrink the resume until it fits on one page
        resume_tex.write_text(build_resume(profile, match, level, job_type), encoding="utf-8")
        ok, pages, msg = compile_tex(resume_tex)
        if not ok:
            state = "tex-only" if "not found" in msg else "error"
            msgs.append(f"resume: {msg}")
            break
        if pages <= 1:
            break
        log(f"    resume is {pages} pages at detail level {level}; trimming")
    else:
        msgs.append("resume still longer than one page")

    letter_tex.write_text(build_letter(profile, job, match, job_type), encoding="utf-8")
    ok, pages, msg = compile_tex(letter_tex)
    if not ok and state == "pdf":
        state = "tex-only" if "not found" in msg else "error"
        msgs.append(f"letter: {msg}")
    for m in msgs:
        log(f"    {m}")
    packet = review.build_request(profile, job, match, resume_tex.read_text(encoding="utf-8"),
                                  letter_tex.read_text(encoding="utf-8"), job_type)
    (folder / review.REQUEST_NAME).write_text(packet, encoding="utf-8")
    return {"dir": str(folder),
            "resume": str(resume_tex.with_suffix(".pdf")) if resume_tex.with_suffix(".pdf").exists() else "",
            "letter": str(letter_tex.with_suffix(".pdf")) if letter_tex.with_suffix(".pdf").exists() else "",
            "state": state, "messages": msgs}
