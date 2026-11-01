"""
Microsoft Careers scraper using the public Azure API Gateway job search endpoint.

The endpoint at gcsb2c.azure-api.net returns structured JSON results without
authentication. The subscription key is a static, publicly embedded client token
extracted from Microsoft's careers page JavaScript.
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

log = create_logger("microsoft")

MICROSOFT_CAREERS_API_BASE = "https://gcsb2c.azure-api.net/jobs/v2/search"
MICROSOFT_CAREERS_SUBSCRIPTION_KEY = "3fe057f6e85c4d3a9b57d6e3aceb9aca"
MICROSOFT_JOB_DETAIL_URL_TEMPLATE = "https://jobs.careers.microsoft.com/global/en/job/{job_id}"
MICROSOFT_API_PAGE_SIZE = 20
MICROSOFT_SUPPORTED_COUNTRY_CODES = {
    "india": "IN",
    "united states": "US",
    "usa": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "canada": "CA",
    "germany": "DE",
    "australia": "AU",
}
MICROSOFT_DEFAULT_COUNTRY_CODE = "IN"


class Microsoft(Scraper):
    """
    Scraper for Microsoft Careers job listings using the Azure API Gateway search endpoint.

    Fetches structured JSON results from gcsb2c.azure-api.net with a static public
    subscription key. Supports keyword search, location filtering, and pagination up to
    the requested result count.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialises the Microsoft scraper with JSON-accepting session headers and the
        Azure API subscription key required by the careers search endpoint.
        """
        super().__init__(Site.MICROSOFT, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=3,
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
                "Ocp-Apim-Subscription-Key": MICROSOFT_CAREERS_SUBSCRIPTION_KEY,
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Searches Microsoft Careers for jobs matching the search term and location in
        scraper_input.

        Paginates through results until results_wanted is reached or no more pages exist.
        Returns a JobResponse containing the collected JobPost objects.
        """
        search_term = scraper_input.search_term or "software engineer"
        location_input = (scraper_input.location or "india").lower()
        country_code = MICROSOFT_SUPPORTED_COUNTRY_CODES.get(location_input, MICROSOFT_DEFAULT_COUNTRY_CODE)
        results_wanted = scraper_input.results_wanted or 25
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        log.info(f"[microsoft] Searching '{search_term}' country={country_code} want={results_wanted}")

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()
        current_page = 1

        while len(collected_jobs) < results_wanted:
            batch = self._fetch_page(
                search_term=search_term,
                country_code=country_code,
                page=current_page,
                timeout=request_timeout,
            )
            if not batch:
                break
            for raw_job in batch:
                job_id = str(raw_job.get("jobId", "")).strip()
                if not job_id or job_id in seen_job_ids:
                    continue
                seen_job_ids.add(job_id)
                job_post = self._build_job_post(raw_job, job_id, country_code)
                collected_jobs.append(job_post)
                if len(collected_jobs) >= results_wanted:
                    break
            current_page += 1

        log.info(f"[microsoft] Complete: {len(collected_jobs)} jobs collected")
        return JobResponse(jobs=collected_jobs)

    def _fetch_page(
        self,
        search_term: str,
        country_code: str,
        page: int,
        timeout: int,
    ) -> list[dict]:
        """
        Fetches a single page of job results from the Azure API Gateway endpoint.

        Returns a list of raw job dicts from the API response, or an empty list on
        any HTTP or parsing error.
        """
        params = {
            "l": "en_us",
            "pg": str(page),
            "pgSz": str(MICROSOFT_API_PAGE_SIZE),
            "o": "Recent",
            "q": search_term,
            "flt.ct": country_code,
        }
        try:
            response = self.session.get(MICROSOFT_CAREERS_API_BASE, params=params, timeout=timeout)
            if response.status_code != 200:
                log.warning(f"[microsoft] HTTP {response.status_code} on page {page}")
                return []
            payload = response.json()
            return payload.get("operationResult", {}).get("result", {}).get("jobs", [])
        except Exception as fetch_error:
            log.error(f"[microsoft] Page {page} fetch error: {type(fetch_error).__name__}: {fetch_error}")
            return []

    def _build_job_post(self, raw_job: dict, job_id: str, fallback_country: str) -> JobPost:
        """
        Constructs a JobPost from a raw job dict returned by the Azure API.

        Extracts title, location, description, posting date, and remote status.
        Falls back to sensible defaults when optional fields are absent.
        """
        properties = raw_job.get("properties", {})
        title = raw_job.get("title", "").strip()
        job_url = MICROSOFT_JOB_DETAIL_URL_TEMPLATE.format(job_id=job_id)
        primary_location = properties.get("primaryLocation") or fallback_country
        description_html = properties.get("description") or properties.get("jobSummary") or ""
        is_remote_position = "remote" in primary_location.lower() or "remote" in title.lower()

        date_posted: date | None = None
        posted_date_raw = properties.get("postedDate") or raw_job.get("postedDate")
        if posted_date_raw:
            try:
                date_posted = datetime.strptime(str(posted_date_raw)[:10], "%Y-%m-%d").date()
            except Exception:
                pass

        return JobPost(
            id=job_id,
            title=title,
            company_name="Microsoft",
            job_url=job_url,
            location=Location(country=primary_location),
            description=description_html,
            date_posted=date_posted,
            is_remote=is_remote_position,
        )
