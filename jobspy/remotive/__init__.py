"""
Remotive remote software jobs board scraper.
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
from jobspy.util import (
    create_session,
    markdown_converter,
    extract_emails_from_text,
    create_logger,
)

log = create_logger("remotive")

REMOTIVE_API_URL = "https://remotive.com/api/remote-jobs"


class Remotive(Scraper):
    """
    Scraper for Remotive's public remote software jobs JSON API.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Remotive scraper.
        """
        super().__init__(Site.REMOTIVE, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=3,
            clear_cookies=True,
        )
        self.session.headers.update(
            {
                "User-Agent": user_agent or "JobCruiser/1.0",
                "Accept": "application/json",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Fetches software-dev remote job postings from Remotive's public JSON API.
        """
        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        try:
            response = self.session.get(
                REMOTIVE_API_URL,
                params={"category": "software-dev"},
                timeout=request_timeout,
            )
            if response.status_code != 200:
                log.warning(f"[remotive] HTTP {response.status_code}")
                return JobResponse(jobs=[])
            payload = response.json()
        except Exception as fetch_error:
            log.error(f"[remotive] Request failed: {type(fetch_error).__name__}: {fetch_error}")
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        for item in payload.get("jobs") or []:
            if not isinstance(item, dict):
                continue
            title = (item.get("title") or "").strip()
            job_url = (item.get("url") or "").strip()
            if not title or not job_url:
                continue

            description_html = item.get("description") or ""
            description = markdown_converter(description_html) if description_html else ""
            salary_text = (item.get("salary") or "").strip()
            if salary_text:
                description = f"Compensation: {salary_text}\n\n{description}".strip()

            location_str = (item.get("candidate_required_location") or "Worldwide").strip()
            date_posted = self._parse_date(item.get("publication_date"))
            emails = extract_emails_from_text(description) if description else []

            jobs.append(
                JobPost(
                    id=str(item.get("id") or ""),
                    title=title,
                    company_name=(item.get("company_name") or "Unknown").strip(),
                    job_url=job_url,
                    location=Location(country=location_str),
                    description=description,
                    date_posted=date_posted,
                    emails=emails,
                    is_remote=True,
                )
            )
            if len(jobs) >= results_wanted:
                break

        return JobResponse(jobs=jobs)

    @staticmethod
    def _parse_date(raw_date: str | None) -> date | None:
        """
        Parses an ISO-like Remotive publication_date string into a date object.
        """
        if not raw_date:
            return None
        try:
            return datetime.strptime(str(raw_date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
