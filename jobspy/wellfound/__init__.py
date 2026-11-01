"""
Wellfound (formerly AngelList Talent) startup job board scraper.

Wellfound renders its job feeds as Inertia.js pages — the full JSON payload is
embedded in a data-page attribute on the root div rather than rendered HTML.
This scraper extracts that payload directly, avoiding the need for a headless browser.
"""

from __future__ import annotations

import json
from datetime import datetime, date

from bs4 import BeautifulSoup

from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, markdown_converter, create_logger

log = create_logger("wellfound")

WELLFOUND_BASE_URL = "https://wellfound.com"
WELLFOUND_TARGET_ROLE_ENDPOINTS = [
    "/role/r/software-engineer",
    "/role/r/backend-engineer",
    "/role/r/frontend-engineer",
    "/role/r/full-stack-engineer",
    "/role/r/devops-engineer",
    "/role/r/data-engineer",
    "/role/r/machine-learning-engineer",
    "/role/l/remote",
]


class Wellfound(Scraper):
    """
    Scraper for Wellfound startup job listings using Inertia.js data-page extraction.

    Wellfound embeds its complete job feed JSON inside a data-page attribute on the page
    root element. This avoids JavaScript rendering and provides clean structured data
    including role, company, location, compensation, and equity information.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialises the Wellfound scraper with browser-compatible session headers
        that satisfy the Inertia.js version negotiation check.
        """
        super().__init__(Site.WELLFOUND, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes Wellfound role and location feed pages for startup job postings.

        Iterates the predefined role endpoints and extracts jobs from the Inertia.js
        data-page JSON payload embedded in each page's HTML. Stops once results_wanted
        is satisfied.
        """
        results_wanted = scraper_input.results_wanted or 25
        request_timeout = getattr(scraper_input, "request_timeout", 60)
        log.info(f"[wellfound] Starting scrape, want={results_wanted}")

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()

        for endpoint_path in WELLFOUND_TARGET_ROLE_ENDPOINTS:
            if len(collected_jobs) >= results_wanted:
                break
            target_url = f"{WELLFOUND_BASE_URL}{endpoint_path}"
            page_jobs = self._scrape_endpoint(target_url, request_timeout, seen_job_ids)
            for job_post in page_jobs:
                collected_jobs.append(job_post)
                if len(collected_jobs) >= results_wanted:
                    break

        log.info(f"[wellfound] Complete: {len(collected_jobs)} jobs collected")
        return JobResponse(jobs=collected_jobs)

    def _scrape_endpoint(
        self,
        target_url: str,
        timeout: int,
        seen_job_ids: set[str],
    ) -> list[JobPost]:
        """
        Fetches a single Wellfound role or location feed page and extracts job postings
        from the embedded Inertia.js data-page JSON payload.

        Returns a list of JobPost objects. Returns an empty list on HTTP errors, missing
        data-page attributes, or JSON parse failures.
        """
        try:
            response = self.session.get(target_url, timeout=timeout)
            if response.status_code != 200:
                log.warning(f"[wellfound] HTTP {response.status_code}: {target_url}")
                return []
            soup = BeautifulSoup(response.text, "html.parser")
            data_page_element = soup.find(attrs={"data-page": True})
            if not data_page_element:
                log.warning(f"[wellfound] No data-page element found at {target_url}")
                return []
            page_payload = json.loads(data_page_element["data-page"])
        except Exception as fetch_error:
            log.error(f"[wellfound] Fetch error at {target_url}: {type(fetch_error).__name__}: {fetch_error}")
            return []

        job_postings = (
            page_payload.get("props", {}).get("jobPostings")
            or page_payload.get("props", {}).get("jobs")
            or page_payload.get("props", {}).get("startupRoles")
            or []
        )
        log.info(f"[wellfound] {len(job_postings)} postings found at {target_url}")

        extracted_jobs: list[JobPost] = []
        for posting in job_postings:
            job_post = self._parse_posting(posting, seen_job_ids)
            if job_post:
                extracted_jobs.append(job_post)
        return extracted_jobs

    def _parse_posting(self, posting: dict, seen_job_ids: set[str]) -> JobPost | None:
        """
        Parses a single job posting dict from the Wellfound Inertia payload into a JobPost.

        Returns None if the posting lacks a usable ID or title, or if the ID has already
        been seen. Mutates seen_job_ids to track processed postings.
        """
        posting_id = str(posting.get("id") or posting.get("slug") or "").strip()
        if not posting_id or posting_id in seen_job_ids:
            return None
        seen_job_ids.add(posting_id)

        title = (posting.get("title") or posting.get("roleName") or "").strip()
        if not title:
            return None

        startup = posting.get("startup") or posting.get("company") or {}
        company_name = (
            startup.get("name") if isinstance(startup, dict) else str(startup)
        ) or "Unknown Startup"

        relative_url = posting.get("jobUrl") or posting.get("url") or f"/jobs/{posting_id}"
        job_url = (
            f"{WELLFOUND_BASE_URL}{relative_url}"
            if relative_url.startswith("/")
            else relative_url
        )

        location_text = str(
            posting.get("locationNames")
            or posting.get("location")
            or posting.get("remote")
            or "Remote"
        )
        if isinstance(location_text, list):
            location_text = ", ".join(location_text)
        is_remote_position = (
            "remote" in location_text.lower()
            or posting.get("remote") is True
        )

        compensation = posting.get("compensation") or posting.get("salary") or ""
        equity = posting.get("equityRange") or posting.get("equity") or ""
        description_raw = posting.get("description") or posting.get("jobDescription") or ""

        description_sections: list[str] = []
        if description_raw:
            description_sections.append(description_raw)
        if compensation:
            description_sections.append(f"Compensation: {compensation}")
        if equity:
            description_sections.append(f"Equity: {equity}")
        full_description = "\n\n".join(description_sections)
        formatted_description = markdown_converter(full_description) if full_description else ""

        date_posted: date | None = None
        created_at_raw = posting.get("createdAt") or posting.get("publishedAt")
        if created_at_raw:
            try:
                date_posted = datetime.strptime(str(created_at_raw)[:10], "%Y-%m-%d").date()
            except Exception:
                pass

        return JobPost(
            id=posting_id,
            title=title,
            company_name=company_name,
            job_url=job_url,
            location=Location(country=location_text),
            description=formatted_description,
            date_posted=date_posted,
            is_remote=is_remote_position,
        )
