"""
SAP SuccessFactors career portal scraper for JobSpy.

SAP SuccessFactors is one of the largest enterprise HCM platforms, used by
Shell, BP, Nestle, Unilever, Pfizer, Novartis, Siemens, Bosch, Sony, Samsung,
and hundreds of other global corporations.

Each company exposes a public career search API at:
  https://{company}.successfactors.com/odata/v2/Requisition
    ?$format=json
    &$select=jobReqId,jobTitle,country,city,department,jobStartDate,description
    &$filter=status eq 'Open'

Alternatively, the Career Posting API (used by the public career site) is at:
  https://{company}.successfactors.com/careers/jobsearch/api/v1/jobs?language=en_US

The OData endpoint is attempted first; the Career API is used as fallback.
"""

from __future__ import annotations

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

log = create_logger("successfactors")

SF_ODATA_URL_TEMPLATE = (
    "https://{company}.successfactors.com/odata/v2/Requisition"
    "?$format=json"
    "&$select=jobReqId,jobTitle,country,city,department,jobStartDate,description,externalJobDescription"
    "&$filter=status+eq+%27Open%27"
    "&$top={limit}"
)

SF_CAREER_API_URL_TEMPLATE = (
    "https://{company}.successfactors.com/careers/jobsearch/api/v1/jobs"
    "?language=en_US&pageSize={limit}"
)

SF_JOB_URL_TEMPLATE = (
    "https://{company}.successfactors.com/careers/jobdetails?jobId={job_id}&company={company}"
)


class SuccessFactors(Scraper):
    """
    Scraper for SAP SuccessFactors enterprise career portals.

    Accepts a company subdomain slug as search_term (e.g. 'sap', 'shell', 'nestle').
    Attempts the OData JSON endpoint first, falls back to the public Career API endpoint.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initializes the SuccessFactors scraper with JSON-accepting session headers.
        """
        super().__init__(Site.SUCCESSFACTORS, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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
                "Accept": "application/json",
            }
        )

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrapes open job requisitions from a SAP SuccessFactors company portal.

        Tries OData v2 Requisition endpoint first; if it returns a non-200 status
        or empty results, falls back to the Career Portal REST API.
        """
        company_slug = (scraper_input.search_term or "").strip().lower()
        if not company_slug:
            return JobResponse(jobs=[])

        log.info(f"[successfactors:{company_slug}] Starting scrape")
        results_limit = min(scraper_input.results_wanted or 100, 200)
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        odata_result = self._try_odata_endpoint(company_slug, results_limit, scraper_input, request_timeout)
        if odata_result.jobs:
            return odata_result

        return self._try_career_api_endpoint(company_slug, results_limit, scraper_input, request_timeout)

    def _try_odata_endpoint(
        self,
        company_slug: str,
        results_limit: int,
        scraper_input: ScraperInput,
        request_timeout: int,
    ) -> JobResponse:
        """
        Attempts to fetch jobs from the SuccessFactors OData v2 Requisition endpoint.
        Returns an empty JobResponse if the endpoint is unavailable or returns no results.
        """
        odata_url = SF_ODATA_URL_TEMPLATE.format(company=company_slug, limit=results_limit)
        try:
            response = self.session.get(odata_url, timeout=request_timeout)
            if response.status_code not in (200, 201):
                log.debug(f"[successfactors:{company_slug}] OData endpoint returned HTTP {response.status_code}")
                return JobResponse(jobs=[])
            payload = response.json()
        except Exception as request_error:
            log.debug(f"[successfactors:{company_slug}] OData request failed: {type(request_error).__name__}")
            return JobResponse(jobs=[])

        raw_items = payload.get("d", {}).get("results", []) if isinstance(payload.get("d"), dict) else []
        if not raw_items:
            return JobResponse(jobs=[])

        return self._parse_odata_items(raw_items, company_slug, scraper_input)

    def _parse_odata_items(
        self,
        raw_items: list[dict],
        company_slug: str,
        scraper_input: ScraperInput,
    ) -> JobResponse:
        """
        Converts OData Requisition records into normalized JobPost objects.
        Applies keyword and location filters based on scraper_input.
        """
        location_filter = (scraper_input.location or "").lower()
        collected_jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for item in raw_items:
            job_id = str(item.get("jobReqId") or "")
            if not job_id or job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            job_title = (item.get("jobTitle") or "").strip()
            if not job_title:
                continue

            city = (item.get("city") or "").strip()
            country = (item.get("country") or "").strip()
            location_string = ", ".join(part for part in [city, country] if part)
            if location_filter and location_filter not in location_string.lower():
                continue

            job_url = SF_JOB_URL_TEMPLATE.format(company=company_slug, job_id=job_id)
            department = (item.get("department") or "").strip()
            description_raw = (
                item.get("externalJobDescription") or item.get("description") or ""
            ).strip()

            description_segments = [job_title]
            if department:
                description_segments.append(f"Department: {department}")
            description_segments.append(f"Location: {location_string}")
            if description_raw:
                description_segments.append(description_raw)
            compiled_description = "\n\n".join(description_segments)

            start_date_raw = item.get("jobStartDate") or ""
            parsed_date = None
            if start_date_raw:
                try:
                    parsed_date = datetime.fromisoformat(start_date_raw[:10]).date()
                except ValueError:
                    pass

            is_remote = (
                scraper_input.is_remote
                or "remote" in location_string.lower()
                or "remote" in job_title.lower()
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
                    is_remote=is_remote,
                )
            )

            if len(collected_jobs) >= (scraper_input.results_wanted or 100):
                break

        log.info(f"[successfactors:{company_slug}] OData: {len(collected_jobs)} jobs parsed")
        return JobResponse(jobs=collected_jobs)

    def _try_career_api_endpoint(
        self,
        company_slug: str,
        results_limit: int,
        scraper_input: ScraperInput,
        request_timeout: int,
    ) -> JobResponse:
        """
        Fallback: fetches jobs from the SuccessFactors Career Portal REST API.
        Used when the OData endpoint is unavailable or returns an empty result set.
        """
        career_url = SF_CAREER_API_URL_TEMPLATE.format(company=company_slug, limit=results_limit)
        try:
            response = self.session.get(career_url, timeout=request_timeout)
            if response.status_code != 200:
                log.info(f"[successfactors:{company_slug}] Career API returned HTTP {response.status_code}")
                return JobResponse(jobs=[])
            payload = response.json()
        except Exception as request_error:
            log.error(f"[successfactors:{company_slug}] Career API request failed: {type(request_error).__name__}: {request_error}")
            return JobResponse(jobs=[])

        raw_jobs = payload.get("jobs") or payload.get("data") or []
        if not raw_jobs:
            return JobResponse(jobs=[])

        location_filter = (scraper_input.location or "").lower()
        collected_jobs: list[JobPost] = []
        seen_ids: set[str] = set()

        for job_data in raw_jobs:
            if not isinstance(job_data, dict):
                continue
            job_id = str(job_data.get("jobId") or job_data.get("id") or "")
            if not job_id or job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            job_title = (job_data.get("jobTitle") or job_data.get("title") or "").strip()
            if not job_title:
                continue

            location_string = (job_data.get("location") or job_data.get("city") or "").strip()
            if location_filter and location_filter not in location_string.lower():
                continue

            job_url = job_data.get("applyUrl") or job_data.get("url") or SF_JOB_URL_TEMPLATE.format(
                company=company_slug, job_id=job_id
            )
            description_raw = (job_data.get("description") or job_data.get("summary") or "").strip()
            compiled_description = f"{job_title}\n\nLocation: {location_string}\n\n{description_raw}".strip()

            is_remote = (
                scraper_input.is_remote
                or "remote" in location_string.lower()
                or "remote" in job_title.lower()
            )

            collected_jobs.append(
                JobPost(
                    id=job_id,
                    title=job_title,
                    company_name=company_slug.capitalize(),
                    job_url=job_url,
                    location=Location(country=location_string),
                    description=compiled_description,
                    is_remote=is_remote,
                )
            )

            if len(collected_jobs) >= results_limit:
                break

        log.info(f"[successfactors:{company_slug}] Career API: {len(collected_jobs)} jobs parsed")
        return JobResponse(jobs=collected_jobs)
