# Werkstudent Finder

A small Windows desktop app (Python + Tkinter, standard library only) for people looking for a **Werkstudent**
(working-student) job in Germany. It:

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
| `python -m unittest discover -s tests` | run the tests |

Build a standalone `.exe`: `python -m pip install pyinstaller`, then `.\build.ps1` → `dist\WerkstudentFinder\`.

## Your data

Everything lives in one visible folder (default `Documents\WerkstudentFinder`):
`profile.json`, `settings.json`, `jobs.db` (SQLite), `logs\`, and `Applications\<date>_<company>_<role>\` with the
resume and letter (`.pdf` + `.tex`), `job.txt` and `match.json`. **Nothing is sent anywhere except the job search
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
app/matching.py   scoring, German-requirement detection
app/sources.py    job sources (Arbeitsagentur; optional LinkedIn), language detection
app/tailor.py     resume + cover letter generation from profile.json
app/latex.py      finds pdflatex and compiles
app/pipeline.py   fetch → score → tailor, with a run lock
app/scheduler.py  Windows Task Scheduler integration
app/gui.py        Tkinter front end
app/data/         example profile.json, layout.tex
tests/            unit tests (a fake job source; no network needed)
```

## Contributing

Issues and pull requests are welcome. Ideas: more job sources that explicitly permit automated access (check their terms first),
a German-language letter template, macOS/Linux scheduling. Please keep the rule that generated text may only contain
what the user wrote in their profile.

## License

MIT, see [LICENSE](LICENSE).
