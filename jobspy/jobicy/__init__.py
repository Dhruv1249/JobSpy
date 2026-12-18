"""
Jobicy remote developer jobs board scraper.
"""

from datetime import date, datetime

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
from jobspy.util import (
    create_session,
    markdown_converter,
    extract_emails_from_text,
    create_logger,
)

log = create_logger("jobicy")

JOBICY_API_URL = "https://jobicy.com/api/v2/remote-jobs"
JOBICY_MAX_COUNT = 50


class Jobicy(Scraper):
    """
    Scraper for Jobicy's public remote engineering jobs JSON API.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Jobicy scraper.
        """
        super().__init__(Site.JOBICY, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Fetches remote engineering jobs from Jobicy's public JSON API.
        """
        results_wanted = min(scraper_input.results_wanted or JOBICY_MAX_COUNT, JOBICY_MAX_COUNT)
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        try:
            response = self.session.get(
                JOBICY_API_URL,
                params={"count": results_wanted, "industry": "dev"},
                timeout=request_timeout,
            )
            if response.status_code != 200:
                log.warning(f"[jobicy] HTTP {response.status_code}")
                return JobResponse(jobs=[])
            payload = response.json()
        except Exception as fetch_error:
            log.error(f"[jobicy] Request failed: {type(fetch_error).__name__}: {fetch_error}")
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        for item in payload.get("jobs") or []:
            if not isinstance(item, dict):
                continue
            title = (item.get("jobTitle") or "").strip()
            job_url = (item.get("url") or "").strip()
            if not title or not job_url:
                continue

            description_html = item.get("jobDescription") or item.get("jobExcerpt") or ""
            description = markdown_converter(description_html) if description_html else ""
            location_str = (item.get("jobGeo") or "Anywhere").strip()
            date_posted = self._parse_date(item.get("pubDate"))
            compensation = self._build_compensation(item)
            emails = extract_emails_from_text(description) if description else []

            jobs.append(
                JobPost(
                    id=str(item.get("id") or ""),
                    title=title,
                    company_name=(item.get("companyName") or "Unknown").strip(),
                    job_url=job_url,
                    location=Location(country=location_str),
                    description=description,
                    compensation=compensation,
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
        Parses Jobicy's pubDate string into a Python date object.
        """
        if not raw_date:
            return None
        try:
            return datetime.strptime(str(raw_date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None

    @staticmethod
    def _build_compensation(item: dict) -> Compensation | None:
        """
        Builds a Compensation model from Jobicy salary fields when valid numeric bounds are present.
        """
        salary_min = item.get("salaryMin")
        salary_max = item.get("salaryMax")
        if not salary_min and not salary_max:
            return None
        try:
            min_val = float(salary_min) if salary_min else None
            max_val = float(salary_max) if salary_max else None
        except (TypeError, ValueError):
            return None

        raw_period = str(item.get("salaryPeriod") or "yearly").lower()
        interval_map = {
            "yearly": CompensationInterval.YEARLY,
            "annual": CompensationInterval.YEARLY,
            "monthly": CompensationInterval.MONTHLY,
            "weekly": CompensationInterval.WEEKLY,
            "daily": CompensationInterval.DAILY,
            "hourly": CompensationInterval.HOURLY,
        }
        return Compensation(
            interval=interval_map.get(raw_period, CompensationInterval.YEARLY),
            min_amount=min_val,
            max_amount=max_val,
            currency=(item.get("salaryCurrency") or "USD").upper(),
        )
