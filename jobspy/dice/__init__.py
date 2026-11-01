"""
Dice technology job board scraper using the public Seitwhere job search JSON API.

Dice's web pages are JavaScript-rendered and cannot be parsed with BeautifulSoup.
The underlying Seitwhere API endpoint used by the Dice frontend is publicly accessible
and returns structured JSON, making it ideal for programmatic access.
"""

from __future__ import annotations

from datetime import datetime, date
from urllib.parse import quote_plus

from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, create_logger

log = create_logger("dice")

DICE_API_BASE_URL = "https://job-search-api.seitwhere.com/v2/search/job"
DICE_JOB_DETAIL_URL_TEMPLATE = "https://www.dice.com/job-detail/{job_id}"
DICE_API_PAGE_SIZE = 50
DICE_US_COUNTRY_CODE = 1
DICE_REMOTE_FLAG_VALUE = 1


class Dice(Scraper):
    """
    Scraper for Dice technology job listings using the Seitwhere JSON search API.

    The Dice frontend communicates with job-search-api.seitwhere.com which returns
    clean JSON without authentication. Results include title, company, location,
    description, and posting date for each listing.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialises the Dice scraper with a browser-compatible session for the
        Seitwhere API endpoint.
        """
        super().__init__(Site.DICE, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=2,
            clear_cookies=True,
        )
        resolved_user_agent = (
            user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_user_agent,
                "Accept": "application/json",
                "Origin": "https://www.dice.com",
                "Referer": "https://www.dice.com/",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Searches Dice for technology job listings matching the search term in scraper_input.

        Paginates through the Seitwhere API until results_wanted is satisfied or the
        API returns no more results. Returns a JobResponse with the collected JobPost objects.
        """
        search_term = scraper_input.search_term or "software engineer"
        is_remote_search = getattr(scraper_input, "is_remote", False)
        results_wanted = scraper_input.results_wanted or 25
        request_timeout = getattr(scraper_input, "request_timeout", 60)
        log.info(f"[dice] Searching '{search_term}' remote={is_remote_search} want={results_wanted}")

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()
        current_page = 1

        while len(collected_jobs) < results_wanted:
            batch = self._fetch_page(
                search_term=search_term,
                is_remote=is_remote_search,
                page=current_page,
                timeout=request_timeout,
            )
            if not batch:
                break
            for raw_job in batch:
                job_post = self._build_job_post(raw_job, seen_job_ids)
                if job_post:
                    collected_jobs.append(job_post)
                    if len(collected_jobs) >= results_wanted:
                        break
            current_page += 1

        log.info(f"[dice] Complete: {len(collected_jobs)} jobs collected")
        return JobResponse(jobs=collected_jobs)

    def _fetch_page(
        self,
        search_term: str,
        is_remote: bool,
        page: int,
        timeout: int,
    ) -> list[dict]:
        """
        Fetches a single page of results from the Seitwhere Dice API.

        Returns the raw list of job dicts from the API response, or an empty list on
        HTTP errors or malformed responses.
        """
        params: dict[str, str | int] = {
            "searchTerm": search_term,
            "countryCode": DICE_US_COUNTRY_CODE,
            "pageSize": DICE_API_PAGE_SIZE,
            "page": page,
            "sort": "-postedDate",
        }
        if is_remote:
            params["filters.isRemote"] = DICE_REMOTE_FLAG_VALUE

        try:
            response = self.session.get(DICE_API_BASE_URL, params=params, timeout=timeout)
            if response.status_code != 200:
                log.warning(f"[dice] HTTP {response.status_code} on page {page}")
                return []
            payload = response.json()
            return payload.get("data", []) or payload.get("jobs", [])
        except Exception as fetch_error:
            log.error(f"[dice] Page {page} fetch error: {type(fetch_error).__name__}: {fetch_error}")
            return []

    def _build_job_post(self, raw_job: dict, seen_job_ids: set[str]) -> JobPost | None:
        """
        Constructs a JobPost from a raw Seitwhere API job dict.

        Returns None if the job lacks a usable ID or if the ID has already been seen.
        Mutates seen_job_ids to prevent duplicates across pages.
        """
        job_id = str(raw_job.get("id") or raw_job.get("jobId") or "").strip()
        if not job_id or job_id in seen_job_ids:
            return None
        seen_job_ids.add(job_id)

        title = (raw_job.get("title") or raw_job.get("jobTitle") or "").strip()
        if not title:
            return None

        company_name = (raw_job.get("companyName") or raw_job.get("company") or "Unknown").strip()
        job_url = DICE_JOB_DETAIL_URL_TEMPLATE.format(job_id=job_id)

        location_string = (
            raw_job.get("location")
            or raw_job.get("workplaceType")
            or "Remote"
        ).strip()
        is_remote_position = (
            "remote" in location_string.lower()
            or raw_job.get("isRemote") is True
            or raw_job.get("workplaceType", "").lower() == "remote"
        )

        description = raw_job.get("jobDescription") or raw_job.get("description") or ""

        date_posted: date | None = None
        posted_date_raw = raw_job.get("postedDate") or raw_job.get("datePosted")
        if posted_date_raw:
            try:
                date_posted = datetime.strptime(str(posted_date_raw)[:10], "%Y-%m-%d").date()
            except Exception:
                pass

        return JobPost(
            id=job_id,
            title=title,
            company_name=company_name,
            job_url=job_url,
            location=Location(country=location_string),
            description=description,
            date_posted=date_posted,
            is_remote=is_remote_position,
        )
