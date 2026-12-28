---
name: tailor-application
description: Improve the resume and cover letter for one job so they answer that posting. Use when the user wants to tailor, customise, rewrite or fix documents for a specific job.
---

The app has already built a first version by picking entries from the profile. Your job is what rules cannot do: make it
answer this posting and read like a person wrote it.

1. Find the job with `python run.py --list`, then run `python run.py --show ID`. If it has no documents, its match is
   below the user's limits; say so and offer to lower `min_match` or raise `top_n` in `settings.json` and refresh.
2. Read the posting, `profile.json` and both `.tex` files. Note the three or four things the employer cares about most and
   which facts in the profile answer them.
3. Edit the `.tex` files in the documents folder:
   - Letter: address the named contact person if there is one, open with the most relevant fact rather than a formula,
     connect the user's evidence to this employer's tasks, and drop anything irrelevant. Keep it to one page.
   - Resume: reorder and tighten bullets and adjust the summary. Do not add skills or change dates, titles or numbers.
   - Write the letter in the language of the posting only if the user's level supports it; otherwise ask.
   - Escape LaTeX characters (`& % $ # _`) in new text.
4. Run `python run.py --compile ID`. Both files must be one page; if not, shorten and compile again. Look at the PDFs.
5. Check every claim once more against the profile. Then tell the user what you changed and why, list anything they must
   confirm, and give the folder path. They send it themselves; afterwards record it with `--set-status ID applied`.
