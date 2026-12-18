"""
Workable ATS public JSON board scraper.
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
    create_logger,
)

log = create_logger("workable")

WORKABLE_V3_LIST_URL = "https://apply.workable.com/api/v3/accounts/{slug}/jobs"
WORKABLE_V2_DETAIL_URL = "https://apply.workable.com/api/v2/accounts/{slug}/jobs/{shortcode}"
WORKABLE_JOB_URL_TEMPLATE = "https://apply.workable.com/{slug}/j/{shortcode}/"


class Workable(Scraper):
    """
    Scraper for Workable ATS boards using public v3 job search and v2 job detail endpoints.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Workable ATS scraper.
        """
        super().__init__(Site.WORKABLE, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Scrapes open job postings for a Workable company slug supplied via search_term.
        """
        company_slug = (scraper_input.search_term or "").strip().lower()
        if not company_slug:
            return JobResponse(jobs=[])

        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        jobs: list[JobPost] = []
        seen_shortcodes: set[str] = set()
        next_page_token: str | None = None

        while len(jobs) < results_wanted:
            payload_body: dict = {
                "query": "",
                "location": [],
                "department": [],
                "worktype": [],
                "remote": [],
            }
            if next_page_token:
                payload_body["token"] = next_page_token

            try:
                response = self.session.post(
                    WORKABLE_V3_LIST_URL.format(slug=company_slug),
                    json=payload_body,
                    timeout=request_timeout,
                )
                if response.status_code != 200:
                    break
                data = response.json()
            except Exception as fetch_error:
                log.debug(f"[workable:{company_slug}] Fetch failed: {type(fetch_error).__name__}: {fetch_error}")
                break

            results = data.get("results") or []
            if not results:
                break

            for item in results:
                if not isinstance(item, dict):
                    continue
                shortcode = str(item.get("shortcode") or "").strip()
                if not shortcode or shortcode in seen_shortcodes:
                    continue
                seen_shortcodes.add(shortcode)

                title = (item.get("title") or "").strip()
                if not title:
                    continue

                detail_data = self._fetch_detail(company_slug, shortcode, min(request_timeout, 15))
                jobs.append(self._build_job_post(company_slug, shortcode, item, detail_data))
                if len(jobs) >= results_wanted:
                    break

            next_page_token = data.get("nextPage")
            if not next_page_token:
                break

        return JobResponse(jobs=jobs)

    def _fetch_detail(self, company_slug: str, shortcode: str, timeout: int) -> dict:
        """
        Fetches full description, requirements, and salary metadata for a Workable shortcode.
        """
        try:
            resp = self.session.get(
                WORKABLE_V2_DETAIL_URL.format(slug=company_slug, shortcode=shortcode),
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
        shortcode: str,
        item: dict,
        detail_data: dict,
    ) -> JobPost:
        """
        Constructs a normalized JobPost from Workable list and detail payloads.
        """
        loc = item.get("location") or {}
        loc_parts = [
            str(part).strip()
            for part in (loc.get("city"), loc.get("region"), loc.get("country"))
            if part
        ]
        location_str = ", ".join(loc_parts) if loc_parts else ("Remote" if item.get("remote") else "Global")

        workplace = str(item.get("workplace") or detail_data.get("workplace") or "").lower()
        is_remote = bool(item.get("remote")) or workplace == "remote" or "remote" in location_str.lower()

        sections: list[str] = []
        for field in ("description", "requirements", "benefits"):
            html_content = detail_data.get(field) or ""
            if html_content:
                sections.append(markdown_converter(html_content))
        description = "\n\n".join(sections).strip()

        date_posted = None
        published_raw = item.get("published") or detail_data.get("published")
        if published_raw:
            try:
                date_posted = datetime.strptime(str(published_raw)[:10], "%Y-%m-%d").date()
            except ValueError:
                pass

        compensation = self._build_compensation(detail_data)

        return JobPost(
            id=shortcode,
            title=(item.get("title") or "").strip(),
            company_name=company_slug.replace("-", " ").title(),
            job_url=WORKABLE_JOB_URL_TEMPLATE.format(slug=company_slug, shortcode=shortcode),
            location=Location(country=location_str),
            description=description,
            compensation=compensation,
            date_posted=date_posted,
            is_remote=is_remote,
        )

    @staticmethod
    def _build_compensation(detail_data: dict) -> Compensation | None:
        """
        Builds Compensation when Workable detail includes salary bounds.
        """
        salary_from = detail_data.get("salary_from")
        salary_to = detail_data.get("salary_to")
        if not salary_from and not salary_to:
            return None
        try:
            min_val = float(salary_from) if salary_from else None
            max_val = float(salary_to) if salary_to else None
        except (TypeError, ValueError):
            return None

        freq = str(detail_data.get("salary_frequency") or "yearly").lower()
        interval_map = {
            "yearly": CompensationInterval.YEARLY,
            "monthly": CompensationInterval.MONTHLY,
            "weekly": CompensationInterval.WEEKLY,
            "daily": CompensationInterval.DAILY,
            "hourly": CompensationInterval.HOURLY,
        }
        return Compensation(
            interval=interval_map.get(freq, CompensationInterval.YEARLY),
            min_amount=min_val,
            max_amount=max_val,
            currency=(detail_data.get("salary_currency_iso_code") or "USD").upper(),
        )
