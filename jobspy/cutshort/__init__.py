"""
Cutshort India tech startup job board scraper.
"""

import json
import re

from jobspy.model import (
    Compensation,
    CompensationInterval,
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, markdown_converter, create_logger

log = create_logger("cutshort")

CUTSHORT_FEED_URLS = [
    "https://cutshort.io/jobs/software-engineering-jobs",
    "https://cutshort.io/jobs/backend-development-jobs",
    "https://cutshort.io/jobs/full-stack-development-jobs",
    "https://cutshort.io/jobs/devops-jobs",
    "https://cutshort.io/jobs/data-science-jobs",
]
NEXT_DATA_REGEX = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


class Cutshort(Scraper):
    """
    Scraper for Cutshort India tech jobs extracting structured __NEXT_DATA__ payloads.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Cutshort scraper.
        """
        super().__init__(Site.CUTSHORT, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=2,
            clear_cookies=True,
        )
        resolved_ua = (
            user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes software, backend, full-stack, DevOps, and data listings from Cutshort.
        """
        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for feed_url in CUTSHORT_FEED_URLS:
            if len(jobs) >= results_wanted:
                break
            try:
                response = self.session.get(feed_url, timeout=request_timeout)
                if response.status_code != 200:
                    continue
                match = NEXT_DATA_REGEX.search(response.text)
                if not match:
                    continue
                next_payload = json.loads(match.group(1))
            except Exception as fetch_err:
                log.debug(f"[cutshort] Fetch failed on {feed_url}: {type(fetch_err).__name__}")
                continue

            raw_jobs = self._extract_jobs_list(next_payload)
            for item in raw_jobs:
                job_id = str(item.get("_id") or "").strip()
                if not job_id or job_id in seen_ids:
                    continue
                seen_ids.add(job_id)

                title = (item.get("headline") or "").strip()
                job_url = (item.get("publicUrl") or "").strip()
                if not title or not job_url:
                    continue

                company_details = item.get("companyDetails") or {}
                company_name = (company_details.get("name") or "Unknown").strip()
                locations = item.get("locations") or []
                location_str = (
                    ", ".join(str(loc) for loc in locations if loc)
                    or item.get("locationsText")
                    or "India"
                )
                remote_type = str(item.get("remoteType") or "").lower()
                is_remote = "remote" in remote_type or "wfh" in remote_type or "remote" in location_str.lower()

                skills = [str(s) for s in (item.get("allSkills") or []) if s]
                raw_desc = item.get("sanitizedComment") or ""
                desc_text = markdown_converter(raw_desc) if raw_desc else ""
                if skills:
                    desc_text = f"Skills: {', '.join(skills)}\n\n{desc_text}".strip()

                compensation = self._build_compensation(item.get("salaryRange"))

                jobs.append(
                    JobPost(
                        id=job_id,
                        title=title,
                        company_name=company_name,
                        job_url=job_url,
                        location=Location(country=location_str),
                        description=desc_text,
                        compensation=compensation,
                        skills=skills or None,
                        is_remote=is_remote,
                    )
                )
                if len(jobs) >= results_wanted:
                    break

        return JobResponse(jobs=jobs)

    @staticmethod
    def _extract_jobs_list(next_payload: dict) -> list[dict]:
        """
        Extracts the hydrated jobs array from Cutshort's React Query dehydratedState payload.
        """
        queries = (
            next_payload.get("props", {})
            .get("pageProps", {})
            .get("dehydratedState", {})
            .get("queries", [])
        )
        for query in queries:
            if not isinstance(query, dict):
                continue
            page_data = (
                query.get("state", {})
                .get("data", {})
                .get("data", {})
                .get("pageData", {})
            )
            if isinstance(page_data, dict) and isinstance(page_data.get("jobs"), list):
                return page_data["jobs"]
        return []

    @staticmethod
    def _build_compensation(salary_range: dict | None) -> Compensation | None:
        """
        Builds a Compensation model from Cutshort's salaryRange dict.
        """
        if not isinstance(salary_range, dict):
            return None
        min_amt = salary_range.get("min")
        max_amt = salary_range.get("max")
        if not min_amt and not max_amt:
            return None
        try:
            min_val = float(min_amt) if min_amt else None
            max_val = float(max_amt) if max_amt else None
        except (TypeError, ValueError):
            return None
        duration = str(salary_range.get("duration") or "YEAR").upper()
        interval = CompensationInterval.MONTHLY if "MONTH" in duration else CompensationInterval.YEARLY
        return Compensation(
            interval=interval,
            min_amount=min_val,
            max_amount=max_val,
            currency=(salary_range.get("currency") or "INR").upper(),
        )
