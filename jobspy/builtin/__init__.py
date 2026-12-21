"""
BuiltIn remote and tech job board scraper.
"""

from bs4 import BeautifulSoup
from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, create_logger

log = create_logger("builtin")

BUILTIN_FEED_URLS = [
    "https://builtin.com/jobs/remote/dev-engineering",
    "https://builtin.com/jobs/remote/data-analytics",
]


class BuiltIn(Scraper):
    """
    Scraper for BuiltIn tech positions using live data-id card markup.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the BuiltIn scraper.
        """
        super().__init__(Site.BUILTIN, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes remote software and data engineering job cards from BuiltIn.
        """
        results_wanted = scraper_input.results_wanted or 50
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        urls = list(BUILTIN_FEED_URLS)
        if scraper_input.search_term and not scraper_input.is_remote:
            urls = [f"https://builtin.com/jobs?search={scraper_input.search_term}"]

        jobs: list[JobPost] = []
        seen_urls: set[str] = set()

        for feed_url in urls:
            if len(jobs) >= results_wanted:
                break
            try:
                response = self.session.get(feed_url, timeout=request_timeout)
                if response.status_code != 200:
                    continue
                soup = BeautifulSoup(response.text or response.content, "html.parser")
            except Exception as fetch_err:
                log.debug(f"[builtin] Request failed for {feed_url}: {type(fetch_err).__name__}")
                continue

            cards = soup.select('div[data-id="job-card"]')
            for card in cards:
                title_elem = card.select_one('a[data-id="job-card-title"]') or card.select_one('a[href^="/job/"]')
                if not title_elem:
                    continue
                title = title_elem.get_text(strip=True)
                href = title_elem.get("href") or ""
                if not title or not href:
                    continue
                job_url = href if href.startswith("http") else f"https://builtin.com{href}"
                if job_url in seen_urls:
                    continue
                seen_urls.add(job_url)

                company_elem = card.select_one('a[data-id="company-title"]')
                company = company_elem.get_text(strip=True) if company_elem else "Unknown"

                card_text = card.get_text(" | ", strip=True)
                location_str = "Remote" if ("remote" in card_text.lower() or "remote" in feed_url) else "USA"
                is_remote = "remote" in location_str.lower() or "remote" in title.lower() or "remote" in card_text.lower()

                job_id = str(card.get("id") or "").replace("job-card-", "").strip() or job_url.rstrip("/").split("/")[-1]

                jobs.append(
                    JobPost(
                        id=job_id,
                        title=title,
                        company_name=company or "Unknown",
                        job_url=job_url,
                        location=Location(country=location_str),
                        description=card_text,
                        is_remote=is_remote,
                    )
                )
                if len(jobs) >= results_wanted:
                    break

        return JobResponse(jobs=jobs)
