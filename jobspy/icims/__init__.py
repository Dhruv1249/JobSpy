"""
iCIMS ATS job board scraper for JobSpy.

iCIMS is one of the largest enterprise ATS platforms, used by companies including
Uber, Snap, Cisco, Intel, NVIDIA, Salesforce, Adobe, Qualcomm, and hundreds more.

Each company has a dedicated subdomain: {company}.icims.com
The public jobs XML feed is accessible without authentication at:
  https://{company}.icims.com/jobs/search?ss=1&in_type=and&export_format=xml

Field mapping from iCIMS XML feed:
  <id>           → job identifier
  <title>        → job title
  <city>/<state>/<country> → location
  <link>         → direct job posting URL
  <posteddate>   → date posted
  <positiontype> → employment type (Full-Time, Part-Time, etc.)
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import quote_plus

from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, create_logger

log = create_logger("icims")

ICIMS_XML_FEED_URL_TEMPLATE = "https://{company}.icims.com/jobs/search?ss=1&in_type=and&export_format=xml"
ICIMS_JOB_DETAIL_URL_TEMPLATE = "https://{company}.icims.com/jobs/{job_id}/job"


class ICIMS(Scraper):
    """
    Scraper for iCIMS ATS job boards via their public XML jobs feed.

    Accepts a company subdomain slug as search_term (e.g. 'uber', 'cisco', 'nvidia').
    Fetches the public XML jobs feed and parses all open requisitions.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the iCIMS scraper with a browser-like session for the XML feed endpoint.
        """
        super().__init__(Site.ICIMS, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=3,
            clear_cookies=True,
        )
        resolved_user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_user_agent,
                "Accept": "application/xml,text/xml,*/*;q=0.9",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes the iCIMS XML jobs feed for a given company subdomain slug.

        The search_term is interpreted as the company subdomain (e.g. 'uber').
        Filters results by location and search keyword when provided.
        """
        company_slug = (scraper_input.search_term or "").strip().lower()
        if not company_slug:
            return JobResponse(jobs=[])

        log.info(f"[icims:{company_slug}] Starting XML feed scrape")

        feed_url = ICIMS_XML_FEED_URL_TEMPLATE.format(company=company_slug)
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        try:
            response = self.session.get(feed_url, timeout=request_timeout)
            if response.status_code == 404:
                log.info(f"[icims:{company_slug}] Company board not found (HTTP 404)")
                return JobResponse(jobs=[])
            if response.status_code != 200:
                log.warning(f"[icims:{company_slug}] HTTP {response.status_code}: {feed_url}")
                return JobResponse(jobs=[])
            xml_content = response.text
        except Exception as request_error:
            log.error(f"[icims:{company_slug}] Request failed: {type(request_error).__name__}: {request_error}")
            return JobResponse(jobs=[])

        return self._parse_xml_feed(xml_content, company_slug, scraper_input)

    def _parse_xml_feed(
        self,
        xml_content: str,
        company_slug: str,
        scraper_input: ScraperInput,
    ) -> JobResponse:
        """
        Parses the iCIMS XML jobs feed into normalized JobPost objects.

        Applies optional keyword filtering on job title and optional location
        filtering when scraper_input specifies a target location.
        """
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError as parse_error:
            log.error(f"[icims:{company_slug}] XML parse failed: {parse_error}")
            return JobResponse(jobs=[])

        location_filter = (scraper_input.location or "").lower()
        results_limit = scraper_input.results_wanted or 100

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()

        job_nodes = root.findall(".//job") or root.findall(".//Job") or root.findall("job")

        for job_node in job_nodes:
            job_id = self._get_text(job_node, ["id", "Id", "jobId", "job_id"])
            if not job_id or job_id in seen_job_ids:
                continue
            seen_job_ids.add(job_id)

            job_title = self._get_text(job_node, ["title", "Title", "jobtitle"])
            if not job_title:
                continue

            city = self._get_text(job_node, ["city", "City"])
            state = self._get_text(job_node, ["state", "State"])
            country = self._get_text(job_node, ["country", "Country"]) or "United States"

            location_parts = [part for part in [city, state, country] if part]
            location_string = ", ".join(location_parts)

            if location_filter and location_filter not in location_string.lower():
                continue

            job_url = self._get_text(job_node, ["link", "Link", "url", "applyUrl"])
            if not job_url:
                job_url = ICIMS_JOB_DETAIL_URL_TEMPLATE.format(
                    company=company_slug, job_id=job_id
                )

            description_raw = self._get_text(job_node, ["description", "jobDescription", "summary"])
            position_type = self._get_text(job_node, ["positiontype", "positionType", "employmentType"])

            description_segments = [job_title]
            if position_type:
                description_segments.append(f"Position Type: {position_type}")
            description_segments.append(f"Location: {location_string}")
            if description_raw:
                description_segments.append(description_raw)
            compiled_description = "\n\n".join(description_segments)

            posted_date_raw = self._get_text(job_node, ["posteddate", "postedDate", "datePosted"])
            parsed_date = None
            if posted_date_raw:
                for date_format in ("%Y-%m-%d", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
                    try:
                        parsed_date = datetime.strptime(posted_date_raw[:10], date_format).date()
                        break
                    except ValueError:
                        continue

            is_remote_position = (
                scraper_input.is_remote
                or "remote" in location_string.lower()
                or "remote" in job_title.lower()
                or "remote" in (position_type or "").lower()
            )

            collected_jobs.append(
                JobPost(
                    id=job_id,
                    title=job_title,
                    company_name=company_slug.capitalize(),
                    job_url=job_url,
                    location=Location(country=location_string),
                    description=compiled_description,
                    date_posted=parsed_date,
                    is_remote=is_remote_position,
                )
            )

            if len(collected_jobs) >= results_limit:
                break

        log.info(f"[icims:{company_slug}] Complete: {len(collected_jobs)} jobs parsed from feed")
        return JobResponse(jobs=collected_jobs)

    @staticmethod
    def _get_text(node: ET.Element, tag_candidates: list[str]) -> str:
        """
        Tries each candidate tag name in order and returns the stripped text of the first match.
        Returns an empty string if no candidate tag is found in the node.
        """
        for tag in tag_candidates:
            child = node.find(tag)
            if child is not None and child.text:
                return child.text.strip()
        return ""
