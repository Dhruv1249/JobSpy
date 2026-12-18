"""
Rippling ATS public JSON job board scraper.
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
    create_logger,
)

log = create_logger("rippling")

RIPPLING_LIST_URL = "https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs"
RIPPLING_DETAIL_URL = "https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs/{uuid}"
RIPPLING_JOB_URL_TEMPLATE = "https://ats.rippling.com/{slug}/jobs/{uuid}"


class Rippling(Scraper):
    """
    Scraper for Rippling ATS public JSON boards and job detail endpoints.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Rippling ATS scraper.
        """
        super().__init__(Site.RIPPLING, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Scrapes open positions from a Rippling ATS board slug passed in search_term.
        """
        company_slug = (scraper_input.search_term or "").strip().lower()
        if not company_slug:
            return JobResponse(jobs=[])

        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        try:
            response = self.session.get(
                RIPPLING_LIST_URL.format(slug=company_slug),
                timeout=request_timeout,
            )
            if response.status_code != 200:
                return JobResponse(jobs=[])
            items = response.json()
            if not isinstance(items, list):
                return JobResponse(jobs=[])
        except Exception as fetch_error:
            log.debug(f"[rippling:{company_slug}] Fetch failed: {type(fetch_error).__name__}: {fetch_error}")
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for item in items:
            if not isinstance(item, dict):
                continue
            job_uuid = str(item.get("uuid") or "").strip()
            if not job_uuid or job_uuid in seen_ids:
                continue
            seen_ids.add(job_uuid)

            title = (item.get("name") or "").strip()
            if not title:
                continue

            detail = self._fetch_detail(company_slug, job_uuid, min(request_timeout, 15))
            jobs.append(self._build_job_post(company_slug, job_uuid, item, detail))
            if len(jobs) >= results_wanted:
                break

        return JobResponse(jobs=jobs)

    def _fetch_detail(self, company_slug: str, job_uuid: str, timeout: int) -> dict:
        """
        Fetches full description and metadata for a Rippling job UUID.
        """
        try:
            resp = self.session.get(
                RIPPLING_DETAIL_URL.format(slug=company_slug, uuid=job_uuid),
                timeout=timeout,
            )
            if resp.status_code == 200:
                payload = resp.json()
                return payload if isinstance(payload, dict) else {}
        except Exception:
            pass
        return {}

    def _build_job_post(
        self,
        company_slug: str,
        job_uuid: str,
        item: dict,
        detail: dict,
    ) -> JobPost:
        """
        Constructs a normalized JobPost from Rippling list and detail responses.
        """
        title = (detail.get("name") or item.get("name") or "").strip()
        company_name = (detail.get("companyName") or company_slug.replace("-", " ").title()).strip()
        job_url = (detail.get("url") or item.get("url") or RIPPLING_JOB_URL_TEMPLATE.format(slug=company_slug, uuid=job_uuid)).strip()

        location_str = self._extract_location(item, detail)
        is_remote = "remote" in location_str.lower() or "remote" in title.lower()
        description = self._extract_description(detail.get("description"))
        date_posted = self._parse_date(detail.get("createdOn"))

        return JobPost(
            id=job_uuid,
            title=title,
            company_name=company_name,
            job_url=job_url,
            location=Location(country=location_str),
            description=description,
            date_posted=date_posted,
            is_remote=is_remote,
        )

    @staticmethod
    def _extract_location(item: dict, detail: dict) -> str:
        """
        Extracts a readable location string from Rippling workLocation or workLocations fields.
        """
        work_locations = detail.get("workLocations")
        if isinstance(work_locations, list) and work_locations:
            first = work_locations[0]
            if isinstance(first, dict):
                label = (first.get("label") or first.get("name") or "").strip()
                if label:
                    return label
            elif isinstance(first, str) and first.strip():
                return first.strip()

        work_loc = item.get("workLocation")
        if isinstance(work_loc, dict):
            label = (work_loc.get("label") or work_loc.get("id") or "").strip()
            if label:
                return label
        return "Remote"

    @staticmethod
    def _extract_description(raw_desc) -> str:
        """
        Converts Rippling description (dict of HTML sections or HTML string) into markdown text.
        """
        if not raw_desc:
            return ""
        if isinstance(raw_desc, dict):
            sections = [
                markdown_converter(str(val))
                for val in raw_desc.values()
                if val
            ]
            return "\n\n".join(sections).strip()
        return markdown_converter(str(raw_desc)).strip()

    @staticmethod
    def _parse_date(raw_date: str | None) -> date | None:
        """
        Parses Rippling createdOn ISO timestamp into a date object.
        """
        if not raw_date:
            return None
        try:
            return datetime.strptime(str(raw_date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
