"""
BreezyHR ATS public JSON feed scraper.
"""

from datetime import date, datetime
from bs4 import BeautifulSoup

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
    create_logger,
)

log = create_logger("breezy")

BREEZY_FEED_URL = "https://{slug}.breezy.hr/json"


class Breezy(Scraper):
    """
    Scraper for BreezyHR ATS public JSON feeds and job posting detail pages.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the BreezyHR ATS scraper.
        """
        super().__init__(Site.BREEZY, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=2,
            clear_cookies=True,
        )
        self.session.headers.update(
            {
                "User-Agent": user_agent or "JobCruiser/1.0",
                "Accept": "application/json,text/html,*/*;q=0.8",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes open positions from a BreezyHR company subdomain JSON feed.
        """
        company_slug = (scraper_input.search_term or "").strip().lower()
        if not company_slug:
            return JobResponse(jobs=[])

        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        try:
            response = self.session.get(
                BREEZY_FEED_URL.format(slug=company_slug),
                timeout=request_timeout,
            )
            if response.status_code != 200:
                return JobResponse(jobs=[])
            items = response.json()
            if not isinstance(items, list):
                return JobResponse(jobs=[])
        except Exception as fetch_error:
            log.debug(f"[breezy:{company_slug}] Fetch failed: {type(fetch_error).__name__}: {fetch_error}")
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for item in items:
            if not isinstance(item, dict):
                continue
            job_id = str(item.get("id") or "").strip()
            if not job_id or job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            title = (item.get("name") or "").strip()
            job_url = (item.get("url") or "").strip()
            if not title or not job_url:
                continue

            company_obj = item.get("company") or {}
            company_name = (
                company_obj.get("name") if isinstance(company_obj, dict) else ""
            ) or company_slug.replace("-", " ").title()

            loc_obj = item.get("location") or {}
            location_str = (
                loc_obj.get("name") if isinstance(loc_obj, dict) else ""
            ) or "Remote"
            is_remote = bool(
                (isinstance(loc_obj, dict) and loc_obj.get("is_remote"))
                or "remote" in location_str.lower()
                or "remote" in title.lower()
            )

            description = self._fetch_description(job_url, min(request_timeout, 15))
            salary_text = (item.get("salary") or "").strip()
            if salary_text and salary_text not in description:
                description = f"Compensation: {salary_text}\n\n{description}".strip()

            date_posted = self._parse_date(item.get("published_date"))

            jobs.append(
                JobPost(
                    id=job_id,
                    title=title,
                    company_name=str(company_name).strip(),
                    job_url=job_url,
                    location=Location(country=str(location_str).strip()),
                    description=description,
                    date_posted=date_posted,
                    is_remote=is_remote,
                )
            )
            if len(jobs) >= results_wanted:
                break

        return JobResponse(jobs=jobs)

    def _fetch_description(self, job_url: str, timeout: int) -> str:
        """
        Fetches and extracts the job description from a BreezyHR HTML posting page.
        """
        try:
            resp = self.session.get(job_url, timeout=timeout)
            if resp.status_code != 200:
                return ""
            soup = BeautifulSoup(resp.text, "html.parser")
            desc_container = soup.find("div", class_="description") or soup.find("section", class_="description")
            if desc_container:
                return markdown_converter(str(desc_container)).strip()
        except Exception:
            pass
        return ""

    @staticmethod
    def _parse_date(raw_date: str | None) -> date | None:
        """
        Parses BreezyHR published_date string into a date object.
        """
        if not raw_date:
            return None
        try:
            return datetime.strptime(str(raw_date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
