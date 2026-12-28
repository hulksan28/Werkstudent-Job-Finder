# Werkstudent Finder

A small Windows desktop app (Python + Tkinter, standard library only) for finding jobs in Germany. It started as a
**Werkstudent** (working-student) finder and still defaults to that, but you choose what you are looking for in
*Settings → What are you looking for?*: working student, internship, full-time job or any kind of job. It:

1. fetches current postings near a city from the Bundesagentur für Arbeit job search (and, if you opt in, public LinkedIn listings),
2. scores each posting against **your own profile** (skills, title, role type, distance, German-language requirement),
3. writes a tailored **one-page resume and cover letter** (LaTeX → PDF) for the best matches and keeps them ready,
4. lets you browse everything in a window, open the documents, and track each application through to the answer,
5. refreshes itself on a schedule (Windows Task Scheduler, every 2 days by default).

It never submits an application. You always apply yourself, on the employer's page.

## Honest limits

- **The match % is a heuristic, not a probability.** Weights: skills 35%, title 25%, role type 15%, distance 10%,
  German 15%. A required German level above yours caps the score; postings with no skill overlap are capped at 35%.
  Open a job to see why it scored as it did. `german_fit()` in `app/matching.py` is meant to be tuned to your situation.
- **Tailoring only selects, orders and quotes what you wrote** in `profile.json`. It never invents experience.
  That also means the output is exactly as truthful as your profile. Proofread every letter before you send it.
- **Letters are in English.** Check the result if a posting is in German.
- **The data source is unofficial.** The Bundesagentur search has no supported public API; this app uses the endpoint
  documented by the community project [bundesAPI/jobsuche-api](https://github.com/bundesAPI/jobsuche-api) with its
  published key. It can change or stop working without notice. This project is not affiliated with or endorsed by
  the Bundesagentur für Arbeit. Please keep the request rate low (the defaults do).
- **LinkedIn is optional, OFF by default, and against LinkedIn's terms.** With *Settings → Also search LinkedIn* the app
  also reads LinkedIn's public "guest" job pages (no sign-in), which finds many more English-language postings.
  LinkedIn's terms of service forbid automated access, even to public pages, so **using it is your own decision and
  risk** (for example, LinkedIn may block your IP address). The app never logs in and never touches your account,
  identifies itself honestly, waits several seconds between requests, and stops for the run when LinkedIn answers
  "too many requests"; only about 20 descriptions are scored per run, the rest on later runs. If you publish a fork or
  run this on behalf of others, consider removing `search_linkedin` from `app/sources.py`.
- **PDFs need LaTeX** (`pdflatex`, e.g. MiKTeX). Without it you get `.tex` files you can compile elsewhere (Overleaf).
- Windows only for the scheduler and the "open file" buttons. The core (matching, tailoring) is plain Python.

## What are you looking for?

| Choice | Search | How the kind of position is rated |
|---|---|---|
| **Working student** (default) | Werkstudent / Working Student, title filter on | student titles score highest; posts that need a finished degree are capped |
| **Internship** | Praktikum / Internship, job-board filter "Praktikum/Trainee" | internships score highest, working-student posts a bit lower |
| **Full-time job** | Data Engineer / Data Scientist / Software Engineer (edit these!), job-board filter "Arbeit, Vollzeit" | a degree is *not* held against you; student/intern posts are rated down; "Senior/Lead/Principal…" titles are rated down for a junior profile |
| **Any kind of job** | your own queries, no title filter | the kind of position does not change the score |

Picking a type fills the search words with that type's defaults, which you can then edit; **for anything other than
Werkstudent you should replace them with the job titles you actually want.** Changing the type re-scores your open
jobs on the next run. In your `profile.json`, write `Seeking {target} in ...` in the summaries and the app turns
`{target}` into "a Werkstudent role", "an internship", "a full-time role" or "a role". Add
`availability.by_type` (see the example profile) so a full-time letter does not say "15 to 20 hours per week".
The presets live in `app/jobtypes.py`; adding your own is a few lines.

## Quick start

```powershell
git clone <this repository>
cd WerkstudentFinder
python run.py                      # opens the app; the data folder is created on first start
```

On first start the app copies the **example profile** (an invented person, "Alex Example") into your data folder
(`Documents\WerkstudentFinder\profile.json`). **Replace everything in it with your own, true information** before you
use any generated document: click *Edit profile*. The format is explained in the `_comment` at the top of the file.
Tags are lowercase and must match skill names or topic words; `gaps` lists skills you do *not* have so that letters
can say so honestly; `letter.background` is the sentence that introduces you in every cover letter.

Command line:

| Command | Purpose |
|---|---|
| `python run.py --run-once` | one headless refresh (what the scheduler runs) |
| `python run.py --install-schedule` / `--remove-schedule` | create / remove the Windows scheduled task |
| `python run.py --data-dir D:\jobs` | keep all data somewhere else |
| `python run.py --where`, `--list`, `--show ID` | see your data folder, the jobs, one job |
| `python run.py --set-status ID applied --note "..."` | record progress |
| `python run.py --compile ID` | rebuild a job's PDFs after you edit its `.tex` files |
| `python -m unittest discover -s tests` | run the tests |

Build a standalone `.exe`: `python -m pip install pyinstaller`, then `.\build.ps1` → `dist\WerkstudentFinder\`.

## Use it with Claude Code (recommended)

The app works on its own, but the best results come from letting Claude run it. Open this folder in
[Claude Code](https://code.claude.com/docs) (the Code tab of the Claude desktop app, or the terminal) and ask in plain
words. It uses your normal Claude Code sign-in; no API key is needed.

| Say | What Claude does |
|---|---|
| "Set up my profile from this CV" | writes `profile.json` from your CV and asks for what is missing |
| "Refresh jobs" | fetches and scores postings, reads the best ones and tells you which are worth applying to |
| "Tailor the documents for the SAP job" | rewrites the letter and resume for that posting, using only facts from your profile |
| "Review my letter" | gives a verdict and the problems, quoting the exact words |
| "I got an interview at ..." | updates the status |

The instructions are in `CLAUDE.md` and `.claude/skills/`. Claude is told never to invent anything about you and never to
submit an application by itself. Still read every document before you send it. Your data folder is outside this repo, so
Claude Code may ask for permission to use it. Claude reads your profile, documents and the postings, so that content is
processed by Anthropic under the terms of your Claude plan.

## Review with another AI

Not using Claude Code? Select a job in the window and click **Copy AI review request**, then paste it into ChatGPT, a
local model or any assistant you like (it is also saved as `Review_Request.md` in the job folder). It contains the
posting, your profile, the resume, the letter and a checklist, and asks for a verdict and the problems with exact quotes.
Your hand edits are included. The app itself calls no AI and sends nothing: the text goes only to whoever you paste it to.
Email, phone, LinkedIn and GitHub are removed; your name stays so the greeting can be checked. An AI can be wrong, so
treat its opinion as a second pair of eyes.

## Your data

Everything lives in one visible folder (default `Documents\WerkstudentFinder`):
`profile.json`, `settings.json`, `jobs.db` (SQLite), `logs\`, and `Applications\<date>_<company>_<role>\` with the
resume and letter (`.pdf` + `.tex`), `job.txt` and `match.json`. **The app sends nothing anywhere except the job search
requests.** Do not commit this folder; the included `.gitignore` excludes it.

If you edit a generated letter by hand, put an empty file named `.keep` in that job's folder: automatic runs will then
never overwrite it.

## Application status

Select a job, choose a status (Applied, No response yet, Received / in review, Interview, Offer, Rejected, Withdrawn,
Dismissed), add an optional note and click *Set status*. Filter the list by *To do*, *Applied / waiting* or *Closed*.
Applied jobs stay listed after the posting expires and are never re-tailored. Each posting is also tagged EN / DE from
its text, with an "English-language postings only" filter.

## Project layout

```
app/jobtypes.py   job-type presets (queries, filters, role model, wording)
app/matching.py   scoring, German-requirement detection
app/sources.py    job sources (Arbeitsagentur; optional LinkedIn), language detection
app/tailor.py     resume + cover letter generation from profile.json
app/review.py     builds the review request you can paste into any AI
app/latex.py      finds pdflatex and compiles
app/pipeline.py   fetch → score → tailor, with a run lock
app/scheduler.py  Windows Task Scheduler integration
app/gui.py        Tkinter front end
app/cli.py        text commands (used by Claude Code)
CLAUDE.md, .claude/skills/   instructions for Claude Code
app/data/         example profile.json, layout.tex
tests/            unit tests (a fake job source; no network needed)
```

## Contributing

Issues and pull requests are welcome. Ideas: more job sources that explicitly permit automated access (check their terms first),
a German-language letter template, macOS/Linux scheduling. Please keep the rule that generated text may only contain
what the user wrote in their profile.

## License

MIT, see [LICENSE](LICENSE).
