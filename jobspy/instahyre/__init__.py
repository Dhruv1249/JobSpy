"""
Instahyre India product tech job board scraper.
"""

import json
import re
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
from jobspy.util import create_session, markdown_converter, create_logger

log = create_logger("instahyre")

INSTAHYRE_FEED_URLS = [
    "https://www.instahyre.com/software-engineering-jobs/",
    "https://www.instahyre.com/backend-engineering-jobs/",
    "https://www.instahyre.com/devops-jobs/",
    "https://www.instahyre.com/data-science-jobs/",
]
INSTAHYRE_JOB_ID_REGEX = re.compile(r"/job-(\d+)")


class Instahyre(Scraper):
    """
    Scraper for Instahyre India software engineering jobs using SSR links and JobPosting JSON-LD details.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the Instahyre scraper.
        """
        super().__init__(Site.INSTAHYRE, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
        Scrapes Instahyre tech job listings and hydrates full JobPosting metadata from detail pages.
        """
        results_wanted = scraper_input.results_wanted or 60
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for feed_url in INSTAHYRE_FEED_URLS:
            if len(jobs) >= results_wanted:
                break
            try:
                response = self.session.get(feed_url, timeout=request_timeout)
                if response.status_code != 200:
                    continue
                soup = BeautifulSoup(response.text, "html.parser")
            except Exception as fetch_err:
                log.debug(f"[instahyre] Fetch failed on {feed_url}: {type(fetch_err).__name__}")
                continue

            for anchor in soup.select('a[href*="/job-"]'):
                href = (anchor.get("href") or "").strip()
                id_match = INSTAHYRE_JOB_ID_REGEX.search(href)
                if not id_match:
                    continue
                job_id = id_match.group(1)
                if job_id in seen_ids:
                    continue
                seen_ids.add(job_id)

                job_url = href if href.startswith("http") else f"https://www.instahyre.com{href}"
                fallback_text = anchor.get_text(" ", strip=True)
                detail_ld = self._fetch_job_posting_ld(job_url, min(request_timeout, 15))
                job_post = self._build_job_post(job_id, job_url, fallback_text, detail_ld)
                if job_post:
                    jobs.append(job_post)
                    if len(jobs) >= results_wanted:
                        break

        return JobResponse(jobs=jobs)

    def _fetch_job_posting_ld(self, job_url: str, timeout: int) -> dict:
        """
        Fetches the Instahyre job detail page and extracts its schema.org JobPosting JSON-LD block.
        """
        try:
            resp = self.session.get(job_url, timeout=timeout)
            if resp.status_code != 200:
                return {}
            soup = BeautifulSoup(resp.text, "html.parser")
            for script in soup.find_all("script", type="application/ld+json"):
                if not script.string:
                    continue
                try:
                    payload = json.loads(script.string)
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload.get("@type") == "JobPosting":
                    return payload
        except Exception:
            pass
        return {}

    def _build_job_post(
        self,
        job_id: str,
        job_url: str,
        fallback_text: str,
        detail_ld: dict,
    ) -> JobPost | None:
        """
        Constructs a normalized JobPost from schema.org JobPosting JSON-LD or fallback link text.
        """
        title = (detail_ld.get("title") or "").strip()
        company_name = ""
        hiring_org = detail_ld.get("hiringOrganization")
        if isinstance(hiring_org, dict):
            company_name = (hiring_org.get("name") or "").strip()

        if not title and " - " in fallback_text:
            parts = fallback_text.split(" - ", 1)
            company_name = company_name or parts[0].strip()
            title = parts[1].strip()
        elif not title:
            title = fallback_text

        if not title:
            return None

        location_str = self._extract_location(detail_ld, job_url)
        is_remote = (
            "remote" in location_str.lower()
            or "work from home" in location_str.lower()
            or "work-from-home" in job_url.lower()
        )
        raw_desc = detail_ld.get("description") or ""
        description = markdown_converter(raw_desc) if raw_desc else fallback_text

        date_posted = None
        if detail_ld.get("datePosted"):
            try:
                date_posted = datetime.strptime(str(detail_ld["datePosted"])[:10], "%Y-%m-%d").date()
            except ValueError:
                pass

        return JobPost(
            id=job_id,
            title=title,
            company_name=company_name or "Unknown",
            job_url=job_url,
            location=Location(country=location_str),
            description=description,
            date_posted=date_posted,
            is_remote=is_remote,
        )

    @staticmethod
    def _extract_location(detail_ld: dict, job_url: str) -> str:
        """
        Extracts a readable location string from Instahyre JSON-LD jobLocation entries.
        """
        job_locations = detail_ld.get("jobLocation")
        if isinstance(job_locations, list) and job_locations:
            names: list[str] = []
            for loc in job_locations:
                if not isinstance(loc, dict):
                    continue
                addr = loc.get("address") or {}
                city = (addr.get("addressLocality") or "").strip()
                country = (addr.get("addressCountry") or "").strip()
                if city and country:
                    names.append(f"{city}, {country}")
                elif city:
                    names.append(city)
            if names:
                return "; ".join(names)
        if "work-from-home" in job_url.lower():
            return "Work From Home, India"
        return "India"
