"""
Microsoft Careers scraper using the public Eightfold PCSX JSON API.
"""

from __future__ import annotations

from datetime import datetime, date

from jobspy.model import (
    JobPost,
    Location,
    JobResponse,
    Scraper,
    ScraperInput,
    Site,
)
from jobspy.util import create_session, create_logger, markdown_converter

log = create_logger("microsoft")

MICROSOFT_PCSX_DOMAIN = "microsoft.com"
MICROSOFT_PCSX_SEARCH_URL = "https://apply.careers.microsoft.com/api/pcsx/search"
MICROSOFT_PCSX_DETAIL_URL = "https://apply.careers.microsoft.com/api/pcsx/position_details"
MICROSOFT_JOB_DETAIL_URL_TEMPLATE = "https://apply.careers.microsoft.com/careers/job/{job_id}"


class Microsoft(Scraper):
    """
    Scraper for Microsoft Careers using the Eightfold PCSX search and position_details endpoints.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialises the Microsoft scraper with JSON-accepting session headers.
        """
        super().__init__(Site.MICROSOFT, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=2,
            clear_cookies=True,
        )
        resolved_user_agent = (
            user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_user_agent,
                "Accept": "application/json",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Searches Microsoft Careers PCSX API for jobs matching query and location, hydrating descriptions.
        """
        search_term = scraper_input.search_term or "software engineer"
        explicit_location = (scraper_input.location or "").strip()
        resolved_location = "" if (scraper_input.is_remote and not explicit_location) else explicit_location
        results_wanted = scraper_input.results_wanted or 25
        request_timeout = getattr(scraper_input, "request_timeout", 60)

        log.info(f"[microsoft] Searching '{search_term}' location='{resolved_location or 'global'}' want={results_wanted}")

        collected_jobs: list[JobPost] = []
        seen_job_ids: set[str] = set()
        start_offset = 0

        while len(collected_jobs) < results_wanted:
            batch = self._fetch_page(
                search_term=search_term,
                location=resolved_location,
                start=start_offset,
                timeout=request_timeout,
            )
            if not batch:
                break

            added_in_batch = 0
            for raw_position in batch:
                job_id = str(raw_position.get("id") or "").strip()
                if not job_id or job_id in seen_job_ids:
                    continue
                seen_job_ids.add(job_id)

                detail_data = self._fetch_position_detail(job_id, min(request_timeout, 20))
                job_post = self._build_job_post(raw_position, detail_data, job_id, resolved_location)
                collected_jobs.append(job_post)
                added_in_batch += 1
                if len(collected_jobs) >= results_wanted:
                    break

            if added_in_batch == 0:
                break
            start_offset += len(batch)

        log.info(f"[microsoft] Complete: {len(collected_jobs)} jobs collected")
        return JobResponse(jobs=collected_jobs)

    def _fetch_page(
        self,
        search_term: str,
        location: str,
        start: int,
        timeout: int,
    ) -> list[dict]:
        """
        Fetches a single page of search positions from the Microsoft PCSX endpoint.
        """
        params = {
            "domain": MICROSOFT_PCSX_DOMAIN,
            "query": search_term,
            "location": location,
            "start": str(start),
        }
        try:
            response = self.session.get(MICROSOFT_PCSX_SEARCH_URL, params=params, timeout=timeout)
            if response.status_code != 200:
                log.warning(f"[microsoft] HTTP {response.status_code} at start={start}")
                return []
            payload = response.json()
            data = payload.get("data") or {}
            positions = data.get("positions") or []
            return positions if isinstance(positions, list) else []
        except Exception as fetch_error:
            log.error(f"[microsoft] Search error at start={start}: {type(fetch_error).__name__}: {fetch_error}")
            return []

    def _fetch_position_detail(self, job_id: str, timeout: int) -> dict:
        """
        Fetches full position details including jobDescription and canonical URL for a job ID.
        """
        params = {
            "position_id": job_id,
            "domain": MICROSOFT_PCSX_DOMAIN,
            "hl": "en",
        }
        try:
            response = self.session.get(MICROSOFT_PCSX_DETAIL_URL, params=params, timeout=timeout)
            if response.status_code != 200:
                return {}
            payload = response.json()
            data = payload.get("data")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _build_job_post(
        self,
        raw_position: dict,
        detail_data: dict,
        job_id: str,
        fallback_location: str,
    ) -> JobPost:
        """
        Constructs a JobPost from PCSX search position and optional detail metadata.
        """
        title = (detail_data.get("name") or raw_position.get("name") or "").strip()
        locations_list = detail_data.get("locations") or raw_position.get("locations") or []
        primary_location = (
            str(locations_list[0]).strip()
            if isinstance(locations_list, list) and locations_list
            else (fallback_location or "Global")
        )

        position_url = detail_data.get("publicUrl") or raw_position.get("positionUrl") or ""
        if position_url.startswith("/"):
            job_url = f"https://apply.careers.microsoft.com{position_url}"
        elif position_url.startswith("http"):
            job_url = position_url
        else:
            job_url = MICROSOFT_JOB_DETAIL_URL_TEMPLATE.format(job_id=job_id)

        description_html = detail_data.get("jobDescription") or ""
        description = markdown_converter(description_html) if description_html else ""

        work_location_option = str(
            detail_data.get("workLocationOption") or raw_position.get("workLocationOption") or ""
        ).lower()
        is_remote_position = (
            work_location_option == "remote"
            or "remote" in primary_location.lower()
            or "remote" in title.lower()
        )

        date_posted: date | None = None
        posted_ts = detail_data.get("postedTs") or raw_position.get("postedTs")
        if posted_ts:
            try:
                date_posted = datetime.fromtimestamp(int(posted_ts)).date()
            except Exception:
                pass

        return JobPost(
            id=job_id,
            title=title,
            company_name="Microsoft",
            job_url=job_url,
            location=Location(country=primary_location),
            description=description,
            date_posted=date_posted,
            is_remote=is_remote_position,
        )
