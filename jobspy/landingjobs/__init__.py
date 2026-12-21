"""
Landing.jobs remote and relocation-sponsored European/global tech job board scraper.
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
from jobspy.util import create_session, markdown_converter, create_logger

log = create_logger("landingjobs")

LANDING_JOBS_API_URL = "https://landing.jobs/api/v1/jobs"


class LandingJobs(Scraper):
    """
    Scraper for Landing.jobs public JSON API covering remote and paid-relocation tech roles.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the LandingJobs scraper.
        """
        super().__init__(Site.LANDING_JOBS, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
                "Accept": "application/json",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Fetches open tech listings from Landing.jobs' public JSON API.
        """
        results_wanted = min(scraper_input.results_wanted or 100, 100)
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        try:
            response = self.session.get(
                LANDING_JOBS_API_URL,
                params={"limit": results_wanted},
                timeout=request_timeout,
            )
            if response.status_code != 200:
                return JobResponse(jobs=[])
            items = response.json()
            if not isinstance(items, list):
                return JobResponse(jobs=[])
        except Exception as fetch_err:
            log.debug(f"[landingjobs] Fetch failed: {type(fetch_err).__name__}")
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = (item.get("title") or "").strip()
            job_url = (item.get("url") or "").strip()
            if not title or not job_url:
                continue

            loc_parts = []
            for loc in item.get("locations") or []:
                if isinstance(loc, dict):
                    city = (loc.get("city") or "").strip()
                    country = (loc.get("country_code") or "").strip()
                    if city and country:
                        loc_parts.append(f"{city}, {country}")
                    elif city or country:
                        loc_parts.append(city or country)
            location_str = "; ".join(loc_parts) or ("Remote" if item.get("remote") else "Europe")
            is_remote = bool(item.get("remote")) or "remote" in location_str.lower()

            desc_sections: list[str] = []
            if item.get("relocation_paid"):
                desc_sections.append("Visa Sponsorship / Relocation Paid: Yes")
            for field in ("role_description", "main_requirements", "nice_to_have"):
                val = item.get(field) or ""
                if val:
                    desc_sections.append(markdown_converter(str(val)))
            description = "\n\n".join(desc_sections).strip()

            date_posted = None
            pub_raw = item.get("published_at") or item.get("created_at")
            if pub_raw:
                try:
                    date_posted = datetime.strptime(str(pub_raw)[:10], "%Y-%m-%d").date()
                except ValueError:
                    pass

            company_name = self._company_from_url(job_url)
            compensation = self._build_compensation(item)

            jobs.append(
                JobPost(
                    id=str(item.get("id") or ""),
                    title=title,
                    company_name=company_name,
                    job_url=job_url,
                    location=Location(country=location_str),
                    description=description,
                    compensation=compensation,
                    date_posted=date_posted,
                    is_remote=is_remote,
                )
            )
            if len(jobs) >= results_wanted:
                break

        return JobResponse(jobs=jobs)

    @staticmethod
    def _company_from_url(job_url: str) -> str:
        """
        Extracts a readable company name from Landing.jobs URL paths (/at/{company}/...).
        """
        parts = [p for p in job_url.split("/") if p]
        for idx, part in enumerate(parts):
            if part == "at" and idx + 1 < len(parts):
                return parts[idx + 1].replace("-", " ").title()
        return "Landing.jobs Employer"

    @staticmethod
    def _build_compensation(item: dict) -> Compensation | None:
        """
        Builds Compensation from Landing.jobs gross_salary_low and gross_salary_high.
        """
        low = item.get("gross_salary_low")
        high = item.get("gross_salary_high")
        if not low and not high:
            return None
        try:
            min_val = float(low) if low else None
            max_val = float(high) if high else None
        except (TypeError, ValueError):
            return None
        return Compensation(
            interval=CompensationInterval.YEARLY,
            min_amount=min_val,
            max_amount=max_val,
            currency=(item.get("currency_code") or "EUR").upper(),
        )
