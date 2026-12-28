---
name: refresh-jobs
description: Fetch current job postings, score them and prepare documents. Use when the user says refresh, find jobs, search jobs, what's new, or asks for the best matches.
---

1. Run `python run.py --where`. If the profile is still the example, do `setup-profile` first.
2. Run `python run.py --run-once` in the background; it takes several minutes. It fetches, scores and writes documents for
   the top matches. If it reports that a run is already active, wait for that one.
3. Run `python run.py --list todo --limit 15`, then `--show ID` for the best five or so and read the postings yourself.
   The score only counts keywords, so correct it with judgment: wrong field, wrong level, German that the user does not
   have, a degree that must be finished, a place that is too far away.
4. Tell the user which jobs you would apply to and why, in a short table: company, role, place, match %, your view. Name
   jobs that score high but do not fit. Say if PDFs are missing because LaTeX is not installed.
5. Offer to tailor the documents for the jobs they pick (`tailor-application`).
