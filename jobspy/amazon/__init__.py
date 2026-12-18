"""
Amazon Jobs direct scraper for JobSpy.
"""

from datetime import date, datetime

from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, create_logger

log = create_logger("amazon")

AMAZON_SEARCH_API_URL = "https://www.amazon.jobs/en/search.json"
AMAZON_MAX_PAGE_SIZE = 100


class Amazon(Scraper):
    """
    Scraper for Amazon Jobs search API with pagination and URL-safe query parameters.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialize Amazon scraper with JSON-accepting session headers.
        """
        super().__init__(Site.AMAZON, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=3,
            clear_cookies=True,
        )
        resolved_ua = (
            user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_ua,
                "Accept": "application/json",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes jobs from Amazon Jobs search API, capping page requests at 100 and paginating via offset.
        """
        search_term = scraper_input.search_term or "software"
        location_input = scraper_input.location or ""
        is_remote_requested = scraper_input.is_remote or "remote" in location_input.lower()
        results_wanted = scraper_input.results_wanted or 25
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        resolved_query = search_term
        if is_remote_requested and "remote" not in resolved_query.lower() and "virtual" not in resolved_query.lower():
            resolved_query = f"{resolved_query} remote"

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()
        offset = 0

        while len(collected_jobs) < results_wanted:
            page_limit = min(results_wanted - len(collected_jobs), AMAZON_MAX_PAGE_SIZE)
            params: dict[str, str | int] = {
                "base_query": resolved_query,
                "result_limit": page_limit,
                "offset": offset,
            }

            normalized_location = location_input.lower().strip()
            if "india" in normalized_location:
                params["country"] = "IND"
            elif "united states" in normalized_location or "usa" in normalized_location or normalized_location == "us":
                params["country"] = "USA"
            elif location_input:
                params["loc_query"] = location_input

            try:
                response = self.session.get(
                    AMAZON_SEARCH_API_URL,
                    params=params,
                    timeout=request_timeout,
                )
                if response.status_code != 200:
                    break
                data = response.json()
            except Exception as fetch_error:
                log.debug(f"[amazon] Fetch error at offset={offset}: {type(fetch_error).__name__}: {fetch_error}")
                break

            raw_jobs_list = data.get("jobs") if isinstance(data, dict) else None
            if not raw_jobs_list:
                break

            for item in raw_jobs_list:
                if not isinstance(item, dict):
                    continue
                job_id = str(item.get("id_icims") or item.get("id") or "").strip()
                if job_id and job_id in seen_job_ids:
                    continue
                if job_id:
                    seen_job_ids.add(job_id)

                title = (item.get("title") or "").strip()
                if not title:
                    continue

                job_path = item.get("job_path") or ""
                job_url = f"https://www.amazon.jobs{job_path}" if job_path.startswith("/") else job_path
                location_str = item.get("location") or location_input or "Global"
                description = (
                    item.get("description")
                    or item.get("basic_qualifications")
                    or ""
                )
                is_virtual_job = (
                    is_remote_requested
                    or item.get("is_virtual") is True
                    or "remote" in location_str.lower()
                    or "virtual" in location_str.lower()
                )
                date_posted = self._parse_posted_date(item.get("posted_date"))

                collected_jobs.append(
                    JobPost(
                        id=job_id or None,
                        title=title,
                        company_name="Amazon",
                        job_url=job_url,
                        location=Location(country=location_str),
                        description=description,
                        date_posted=date_posted,
                        is_remote=is_virtual_job,
                    )
                )
                if len(collected_jobs) >= results_wanted:
                    break

            if len(raw_jobs_list) < page_limit:
                break
            offset += len(raw_jobs_list)

        return JobResponse(jobs=collected_jobs)

    @staticmethod
    def _parse_posted_date(raw_date: str | None) -> date | None:
        """
        Parses Amazon's posted_date string into a Python date object when present.
        """
        if not raw_date:
            return None
        cleaned = str(raw_date).strip()
        for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
        return None
