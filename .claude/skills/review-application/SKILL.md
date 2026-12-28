---
name: review-application
description: Give an honest opinion on the generated resume and cover letter for a job. Use when the user asks to check, review or judge their documents or letter.
---

1. Find the job with `python run.py --list`, then run `python run.py --show ID`. Read `profile.json` and both `.tex`
   files in the documents folder.
2. Check, most serious first:
   - claims the profile does not support (skills, numbers, employers, language level, availability)
   - whether the strongest evidence for this posting is visible or buried
   - greeting, company, job title, contact person and reference number
   - gap sentences: real, needed, well put?
   - statements on German and English against both the profile and the posting
   - hours, duration and start date against the posting
   - anything the posting asks for that is missing (transcript, salary expectation, start date)
   - stiff, repeated or vague wording, typos, leftover placeholders
3. Answer with a verdict (send as is / small fixes / needs work) and the problems, quoting the exact words with a fix for
   each. If it is good, say so; do not invent problems.
4. Change nothing yet. Offer to make the fixes (`tailor-application`).
