"""Job sources.

Source: Bundesagentur fuer Arbeit "Jobsuche" (the job board behind arbeitsagentur.de).
It has no officially supported public API; this uses the endpoint documented by the community project
bundesAPI/jobsuche-api with its published client key. It may change without notice, so each source is isolated
behind the same small interface (fetch -> list of job dicts) and failures are reported, never crash the app.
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
                      "page": page, "veroeffentlichtseit": settings.max_age_days}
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
    return fetch_arbeitsagentur_description(job["ref"])


def fetch_jobs(settings, log: Log) -> list[dict]:
    """Entry point used by the pipeline. To add another source, return its jobs here (same dict shape)."""
    return search_arbeitsagentur(settings, log)
