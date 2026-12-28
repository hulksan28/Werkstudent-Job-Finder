---
name: setup-profile
description: Create or update the user's profile.json from their CV or answers. Use on first use, when --where says the profile is still the example, or when the user wants to add a skill, job, project or language level.
---

1. Run `python run.py --where` to find the profile. Read it and `app/data/profile.json` (the example shows the format).
2. Ask the user for their CV (a file or pasted text) if they have not given one. Read it completely.
3. Fill every section from the CV only. Replace all of the example; nothing invented may remain.
   - Bullets keep the user's facts and numbers. `tags` are lowercase and match skill names; an untagged bullet is never picked.
   - `fit_sentences` are 6 to 8 complete sentences for letters, each backed by one entry of the CV.
   - `gaps` are skills common in the user's field that the CV does not show, with an honest `related` sentence.
   - `letter.background` introduces the user in one sentence. Keep `{target}` in the summaries.
4. Ask, in one message, for whatever the CV does not say: hours per week, start date, German level, kind of job, city and
   radius. Put the search settings into `settings.json` (`job_type`, `city`, `radius_km`, `queries`; presets are in
   `app/jobtypes.py`). If `settings.json` does not exist, create it with just those keys.
5. Back up an existing non-example profile as `profile.json.bak` before changing it. Check that the file is valid JSON.
6. Show the user a short summary of what you wrote and what you left out, and ask them to correct it.
