"""
Arbeitnow tech and visa-sponsorship job board scraper.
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

log = create_logger("arbeitnow")

ARBEITNOW_API_URL = "https://www.arbeitnow.com/api/job-board-api"
ARBEITNOW_MAX_PAGES = 3


class Arbeitnow(Scraper):
    """
    Scraper for Arbeitnow's public JSON API covering remote and visa-sponsored European/global tech jobs.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Arbeitnow scraper.
        """
        super().__init__(Site.ARBEITNOW, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Fetches tech job postings from Arbeitnow's paginated public JSON API.
        """
        results_wanted = scraper_input.results_wanted or 150
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        jobs: list[JobPost] = []
        seen_slugs: set[str] = set()
        next_url: str | None = ARBEITNOW_API_URL
        page_count = 0

        while next_url and len(jobs) < results_wanted and page_count < ARBEITNOW_MAX_PAGES:
            page_count += 1
            try:
                response = self.session.get(next_url, timeout=request_timeout)
                if response.status_code != 200:
                    log.warning(f"[arbeitnow] HTTP {response.status_code} on page {page_count}")
                    break
                payload = response.json()
            except Exception as fetch_error:
                log.error(f"[arbeitnow] Request failed on page {page_count}: {type(fetch_error).__name__}: {fetch_error}")
                break

            items = payload.get("data") or []
            if not items:
                break

            for item in items:
                if not isinstance(item, dict):
                    continue
                slug = str(item.get("slug") or "").strip()
                if slug and slug in seen_slugs:
                    continue
                if slug:
                    seen_slugs.add(slug)

                title = (item.get("title") or "").strip()
                job_url = (item.get("url") or "").strip()
                if not title or not job_url:
                    continue

                raw_tags = [str(tag).strip() for tag in (item.get("tags") or []) if tag]
                description_html = item.get("description") or ""
                description = markdown_converter(description_html) if description_html else ""
                if any("visa" in tag.lower() for tag in raw_tags):
                    description = f"Visa Sponsorship: Available (Tags: {', '.join(raw_tags)})\n\n{description}".strip()
                elif raw_tags:
                    description = f"Tags: {', '.join(raw_tags)}\n\n{description}".strip()

                location_str = (item.get("location") or "Remote").strip()
                is_remote = bool(item.get("remote")) or "remote" in location_str.lower()
                date_posted = self._parse_timestamp(item.get("created_at"))
                emails = extract_emails_from_text(description) if description else []

                jobs.append(
                    JobPost(
                        id=slug or None,
                        title=title,
                        company_name=(item.get("company_name") or "Unknown").strip(),
                        job_url=job_url,
                        location=Location(country=location_str),
                        description=description,
                        date_posted=date_posted,
                        emails=emails,
                        is_remote=is_remote,
                    )
                )
                if len(jobs) >= results_wanted:
                    break

            links = payload.get("links") or {}
            next_url = links.get("next") if isinstance(links, dict) else None

        return JobResponse(jobs=jobs)

    @staticmethod
    def _parse_timestamp(created_at) -> date | None:
        """
        Converts an Arbeitnow Unix timestamp into a Python date object.
        """
        if not created_at:
            return None
        try:
            return datetime.fromtimestamp(int(created_at)).date()
        except Exception:
            return None
