"""Job sources.

Source 1: Bundesagentur fuer Arbeit "Jobsuche" (the job board behind arbeitsagentur.de).
It has no officially supported public API; this uses the endpoint documented by the community project
bundesAPI/jobsuche-api with its published client key. It may change without notice, so each source is isolated
behind the same small interface (fetch -> list of job dicts) and failures are reported, never crash the app.

Source 2 (OFF by default, opt-in): public LinkedIn job listings, read from the "guest" pages that anyone can open
without signing in. WARNING: LinkedIn's terms of service forbid automated access, even to public pages. Enabling it
is your own decision and risk. The app never logs in and never uses your account, goes slowly (one request every
few seconds) and stops for the run as soon as LinkedIn answers "too many requests".
"""
from __future__ import annotations

import base64
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from . import jobtypes

BASE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
API_KEY = "jobboerse-jobsuche"
JOB_PAGE = "https://www.arbeitsagentur.de/jobsuche/jobdetail/"
USER_AGENT = "WerkstudentFinder (open-source personal job search tool)"

Log = Callable[[str], None]


class SourceError(RuntimeError):
    pass


def _get_json(url: str, retries: int = 3, timeout: int = 30) -> dict:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"X-API-Key": API_KEY, "User-Agent": USER_AGENT,
                                                       "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (400, 401, 403, 404):  # will not get better by retrying
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise SourceError(f"{url.split('?')[0]}: {last}")


_MD = re.compile(r"[*_`#>]+")


def clean_description(text: str) -> str:
    """The detail endpoint returns light markdown / HTML; reduce to plain text."""
    text = html.unescape(text or "")
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _MD.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _location(item: dict) -> str:
    try:
        return (item["stellenlokationen"][0]["adresse"].get("ort") or "").strip()
    except (KeyError, IndexError, TypeError):
        return ""


def search_arbeitsagentur(settings, log: Log) -> list[dict]:
    """Run every configured query; return de-duplicated, title-filtered job dicts (without descriptions)."""
    title_re = re.compile(settings.title_filter, re.I) if settings.title_filter else None
    found: dict[str, dict] = {}
    errors = 0
    for q in settings.queries:
        for page in range(1, settings.pages_per_query + 1):
            params = {"was": q, "wo": settings.city, "umkreis": settings.radius_km, "size": settings.page_size,
                      "page": page, "veroeffentlichtseit": settings.max_age_days,
                      **jobtypes.get(getattr(settings, "job_type", None)).api_params}
            url = f"{BASE}/pc/v6/jobs?{urllib.parse.urlencode(params)}"
            try:
                data = _get_json(url)
            except SourceError as e:
                errors += 1
                log(f"  search failed for '{q}' page {page}: {e}")
                break
            items = data.get("ergebnisliste") or []
            for it in items:
                ref = it.get("referenznummer")
                title = it.get("stellenangebotsTitel") or ""
                if not ref or (title_re and not title_re.search(title)):
                    continue
                found.setdefault(f"ba:{ref}", {
                    "id": f"ba:{ref}", "source": "arbeitsagentur", "ref": ref, "title": title.strip(),
                    "company": (it.get("firma") or "").strip() or "Unknown employer",
                    "location": _location(it), "distance_km": it.get("entfernung"),
                    "posted": (it.get("veroeffentlichungszeitraum") or {}).get("von")
                              or it.get("datumErsteVeroeffentlichung") or "",
                    "url": JOB_PAGE + urllib.parse.quote(ref), "description": ""})
            if len(items) < settings.page_size:
                break
            time.sleep(0.3)
        log(f"  '{q}': {len(found)} unique so far")
        time.sleep(0.3)
    if errors and not found:
        raise SourceError("All searches failed. Check your internet connection (or the source may have changed).")
    return list(found.values())


def fetch_arbeitsagentur_description(ref: str) -> str:
    token = base64.b64encode(ref.encode("utf-8")).decode("ascii")
    data = _get_json(f"{BASE}/pc/v4/jobdetails/{urllib.parse.quote(token)}")
    return clean_description(data.get("stellenangebotsBeschreibung", ""))


# ---------------------------------------------------------------- LinkedIn (public guest pages)
LI_SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
LI_DETAIL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/"
LI_JOB_PAGE = "https://www.linkedin.com/jobs/view/"
LI_DELAY = 3.5      # seconds between requests: be a polite visitor, not a crawler
LI_COOLDOWN = 45    # seconds to wait once after 'too many requests' before giving up for this run

# Rough road distance from Paderborn in km for towns in OWL / North Hesse. Only used when your city is Paderborn;
# for any other city LinkedIn distances stay unknown (distance then counts neutrally in the score).
_KM_FROM_PADERBORN = {
    "paderborn": 0, "delbruck": 12, "salzkotten": 12, "bad lippspringe": 8, "lichtenau": 20, "borchen": 8,
    "bueren": 28, "buren": 28, "bad wunnenberg": 25, "hovelhof": 15, "schloss holte-stukenbrock": 18,
    "bad driburg": 32, "warburg": 40, "detmold": 32, "lemgo": 45, "bad salzuflen": 42, "herford": 55,
    "bielefeld": 40, "gutersloh": 35, "rheda-wiedenbruck": 33, "verl": 24, "rietberg": 28, "lippstadt": 30,
    "soest": 45, "hamm": 70, "kassel": 100, "hoxter": 45, "beverungen": 55, "marsberg": 50, "brilon": 55,
    "arnsberg": 75, "bestwig": 65, "espelkamp": 90, "minden": 80, "hannover": 140, "dortmund": 110,
}


class RateLimited(SourceError):
    pass


def _norm_place(text: str) -> str:
    t = text.lower().split(",")[0].strip()
    for a, b in (("\u00e4", "a"), ("\u00f6", "o"), ("\u00fc", "u"), ("\u00df", "ss")):
        t = t.replace(a, b)
    return t


def _get_text(url: str, retries: int = 2, timeout: int = 30) -> str:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.8"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited("LinkedIn asked us to slow down (HTTP 429)") from e
            last = e
            if e.code in (400, 401, 403, 404):
                break
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise SourceError(f"{url.split('?')[0]}: {last}")


_LI_ID = re.compile(r"urn:li:jobPosting:(\d+)")
_LI_TITLE = re.compile(r"base-search-card__title[^>]*>\s*([^<]+)")
_LI_COMPANY = re.compile(r"base-search-card__subtitle[^>]*>.*?<a[^>]*>\s*([^<]+)", re.S)
_LI_LOC = re.compile(r"job-search-card__location[^>]*>\s*([^<]+)")
_LI_DATE = re.compile(r'datetime="([^"]+)"')


def parse_linkedin_cards(page: str, city: str = "") -> list[dict]:
    jobs = []
    home = city.strip().lower() == "paderborn"  # the distance table below only knows the area around Paderborn
    for card in page.split("<li>")[1:]:
        jid, title = _LI_ID.search(card), _LI_TITLE.search(card)
        if not (jid and title):
            continue
        company, loc, date = _LI_COMPANY.search(card), _LI_LOC.search(card), _LI_DATE.search(card)
        location = html.unescape(loc.group(1).strip()) if loc else ""
        jobs.append({"id": f"li:{jid.group(1)}", "source": "linkedin", "ref": jid.group(1),
                     "title": html.unescape(title.group(1).strip()),
                     "company": html.unescape(company.group(1).strip()) if company else "Unknown employer",
                     "location": location.replace(", Germany", ""),
                     "distance_km": _KM_FROM_PADERBORN.get(_norm_place(location)) if home else None,
                     "posted": date.group(1) if date else "",
                     "url": f"{LI_JOB_PAGE}{jid.group(1)}", "description": ""})
    return jobs


def _li_get(url: str) -> str:
    """One LinkedIn request; after a 429 wait once (cool-down) and retry, then let RateLimited propagate."""
    try:
        return _get_text(url)
    except RateLimited:
        time.sleep(LI_COOLDOWN)
        return _get_text(url)


def search_linkedin(settings, log: Log) -> list[dict]:
    title_re = re.compile(settings.title_filter, re.I) if settings.title_filter else None
    found: dict[str, dict] = {}
    for q in settings.web_queries:
        for page in range(settings.web_pages):
            params = {"keywords": q, "location": f"{settings.city}, Germany", "distance": settings.radius_km,
                      "f_TPR": f"r{settings.max_age_days * 86400}", "start": page * 10}
            try:
                cards = parse_linkedin_cards(_li_get(f"{LI_SEARCH}?{urllib.parse.urlencode(params)}"), settings.city)
            except RateLimited as e:
                log(f"  LinkedIn: {e}; stopping this source for today (it will be retried next run).")
                return list(found.values())
            time.sleep(LI_DELAY)
            for j in cards:
                if title_re is None or title_re.search(j["title"]):
                    found.setdefault(j["id"], j)
            if len(cards) < 10:
                break
        log(f"  LinkedIn '{q}': {len(found)} unique so far")
    return list(found.values())


def fetch_linkedin_description(ref: str) -> str:
    page = _li_get(LI_DETAIL + urllib.parse.quote(ref))
    time.sleep(LI_DELAY)
    m = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', page, re.S)
    return clean_description(m.group(1)) if m else ""


# ---------------------------------------------------------------- language of a posting
_EN = set("the and you your our with will for to of we team experience are is have working skills ability join".split())
_DE = set("und der die das wir sie mit f\u00fcr du dein deine ihre uns bei ein eine ist sind von zu im den dem auf".split())


def detect_language(text: str) -> str:
    """'en', 'de' or 'both' (bilingual posting) from simple stop-word counts; '' if there is too little text."""
    words = re.findall(r"[a-z\u00e4\u00f6\u00fc\u00df]+", (text or "").lower())
    if len(words) < 25:
        return ""
    en, de = sum(w in _EN for w in words), sum(w in _DE for w in words)
    if en >= 2 * de:
        return "en"
    if de >= 2 * en:
        return "de"
    return "both"


# ---------------------------------------------------------------- entry points
def fetch_description(job: dict) -> str:
    if job.get("source") == "linkedin":
        return fetch_linkedin_description(job["ref"])
    return fetch_arbeitsagentur_description(job["ref"])


def _dedupe_key(job: dict) -> tuple[str, str]:
    squash = lambda t: re.sub(r"[^a-z0-9]+", "", t.lower())  # noqa: E731
    title = re.sub(r"\((?:m|w|d|f|g|x|\*|/|\s|all gender|gn)+\)|[mwdfgx]\s*/\s*[mwdfgx](\s*/\s*[mwdfgx])?", "", job["title"], flags=re.I)
    return squash(job["company"])[:18], squash(title)[:40]


def fetch_jobs(settings, log: Log) -> list[dict]:
    """Entry point used by the pipeline: all sources, merged, same posting only once (Arbeitsagentur wins ties)."""
    jobs = search_arbeitsagentur(settings, log)
    if getattr(settings, "use_linkedin", False):
        log("Searching LinkedIn (public pages, no sign-in) ...")
        try:
            jobs += search_linkedin(settings, log)
        except SourceError as e:
            log(f"  LinkedIn skipped: {e}")
    seen, out = set(), []
    for j in jobs:
        key = _dedupe_key(j)
        if key in seen:
            continue
        seen.add(key)
        out.append(j)
    return out
