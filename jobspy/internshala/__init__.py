"""
Internshala India early-career tech jobs and internships scraper.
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
from jobspy.util import create_session, markdown_converter, create_logger

log = create_logger("internshala")

INTERNSHALA_FEED_URLS = [
    "https://internshala.com/jobs/software-development-jobs/",
    "https://internshala.com/jobs/backend-development-jobs/",
    "https://internshala.com/jobs/work-from-home-software-development-jobs/",
    "https://internshala.com/internships/software-development-internship/",
]


class Internshala(Scraper):
    """
    Scraper for Internshala India software development jobs and engineering internships.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Internshala scraper.
        """
        super().__init__(Site.INTERNSHALA, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Scrapes software development job and internship cards from Internshala and hydrates full descriptions.
        """
        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for feed_url in INTERNSHALA_FEED_URLS:
            if len(jobs) >= results_wanted:
                break
            try:
                response = self.session.get(feed_url, timeout=request_timeout)
                if response.status_code != 200:
                    continue
                soup = BeautifulSoup(response.text, "html.parser")
            except Exception as fetch_err:
                log.debug(f"[internshala] Fetch failed on {feed_url}: {type(fetch_err).__name__}")
                continue

            for card in soup.select(".individual_internship"):
                job_id = str(card.get("internshipid") or "").strip()
                title_elem = card.select_one(".job-title-href")
                if not title_elem:
                    continue
                title = title_elem.get_text(strip=True)
                href = (card.get("data-href") or title_elem.get("href") or "").strip()
                if not title or not href:
                    continue
                if not job_id:
                    job_id = href.rstrip("/").split("/")[-1]
                if job_id in seen_ids:
                    continue
                seen_ids.add(job_id)

                job_url = href if href.startswith("http") else f"https://internshala.com{href}"
                comp_elem = card.select_one(".company-name")
                company = comp_elem.get_text(strip=True) if comp_elem else "Unknown"

                loc_elems = card.select(".locations a, .location_link")
                loc_parts = [el.get_text(strip=True) for el in loc_elems if el.get_text(strip=True)]
                location_str = ", ".join(loc_parts) if loc_parts else "India"
                is_remote = "work from home" in location_str.lower() or "remote" in location_str.lower() or "work-from-home" in feed_url

                description = self._fetch_detail_description(job_url, min(request_timeout, 15))

                jobs.append(
                    JobPost(
                        id=job_id,
                        title=title,
                        company_name=company or "Unknown",
                        job_url=job_url,
                        location=Location(country=f"{location_str}, India" if "india" not in location_str.lower() else location_str),
                        description=description,
                        is_remote=is_remote,
                    )
                )
                if len(jobs) >= results_wanted:
                    break

        return JobResponse(jobs=jobs)

    def _fetch_detail_description(self, job_url: str, timeout: int) -> str:
        """
        Fetches full job description text from an Internshala detail page.
        """
        try:
            resp = self.session.get(job_url, timeout=timeout)
            if resp.status_code != 200:
                return ""
            soup = BeautifulSoup(resp.text, "html.parser")
            container = soup.select_one(".internship_details") or soup.select_one(".text-container")
            if container:
                return markdown_converter(str(container)).strip()
        except Exception:
            pass
        return ""
