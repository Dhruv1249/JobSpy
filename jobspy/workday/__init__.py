"""
Workday ATS job board scraper supporting multi-shard myworkdayjobs and myworkdaysite portals.
"""

from collections.abc import Callable
import time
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

log = create_logger("workday")

WORKDAY_PAGE_SIZE = 20
WORKDAY_FALLBACK_SITE_PATHS = [
    "External",
    "External_Career_Site",
    "Careers",
    "external_experienced",
]
DEFAULT_WORKDAY_REQUEST_TIMEOUT = 15
DEFAULT_WORKDAY_DETAIL_TIMEOUT = 10
DEFAULT_WORKDAY_MAX_DURATION_SECONDS = 120.0
DEFAULT_WORKDAY_RETRY_TOTAL = 2
DEFAULT_WORKDAY_RETRY_DELAY = 1.0
DEFAULT_WORKDAY_RETRY_BACKOFF_MAX = 10.0


class Workday(Scraper):
    """
    Scraper for Workday careers site JSON API across wdN shards and custom career site paths.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
        request_timeout: int = DEFAULT_WORKDAY_REQUEST_TIMEOUT,
        detail_timeout: int = DEFAULT_WORKDAY_DETAIL_TIMEOUT,
        max_duration_seconds: float | None = DEFAULT_WORKDAY_MAX_DURATION_SECONDS,
        respect_retry_after_header: bool = False,
        retry_total: int = DEFAULT_WORKDAY_RETRY_TOTAL,
        retry_delay: float = DEFAULT_WORKDAY_RETRY_DELAY,
        retry_backoff_max: float = DEFAULT_WORKDAY_RETRY_BACKOFF_MAX,
        location_filter: Callable[[str, bool], bool] | None = None,
    ):
        """
        Initialize Workday scraper with bounded retries, per-board deadlines, and optional pre-detail location filter.
        """
        super().__init__(Site.WORKDAY, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
        self.request_timeout = request_timeout
        self.detail_timeout = detail_timeout
        self.max_duration_seconds = max_duration_seconds
        self.location_filter = location_filter
        self.session = create_session(
            proxies=self.proxies,
            ca_cert=ca_cert,
            is_tls=False,
            has_retry=True,
            delay=retry_delay,
            clear_cookies=True,
            retry_total=retry_total,
            respect_retry_after_header=respect_retry_after_header,
            backoff_max=retry_backoff_max,
        )
        resolved_ua = (
            user_agent
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.session.headers.update(
            {
                "User-Agent": resolved_ua,
                "Accept": "application/json",
            }
        )

    @staticmethod
    def parse_workday_slug(raw_slug: str) -> tuple[str, list[tuple[str, str]]]:
        """
        Parses structured slugs (<tenant>.<wdN>.<myworkdayjobs|myworkdaysite>.<site>) or legacy tenant slugs
        into (company_name, [(host, site_path), ...]).
        """
        cleaned = (raw_slug or "").strip()
        if not cleaned:
            return "", []

        parts = cleaned.split(".")
        if len(parts) >= 4 and parts[2] in ("myworkdayjobs", "myworkdaysite") and parts[1].startswith("wd"):
            tenant = parts[0]
            shard = parts[1]
            domain = f"{parts[2]}.com"
            site_path = ".".join(parts[3:])
            return tenant, [(f"{tenant}.{shard}.{domain}", site_path)]

        if len(parts) == 3 and parts[2] in ("myworkdayjobs", "myworkdaysite") and parts[1].startswith("wd"):
            tenant = parts[0]
            host = f"{tenant}.{parts[1]}.{parts[2]}.com"
            return tenant, [(host, path) for path in WORKDAY_FALLBACK_SITE_PATHS]

        tenant = parts[0]
        candidates: list[tuple[str, str]] = []
        for domain in ("myworkdayjobs.com", "myworkdaysite.com"):
            for shard in ("wd5", "wd1", "wd3", "wd12"):
                host = f"{tenant}.{shard}.{domain}"
                for path in WORKDAY_FALLBACK_SITE_PATHS:
                    candidates.append((host, path))
        return tenant, candidates

    def _compute_deadline(self) -> float | None:
        """
        Returns the monotonic deadline timestamp for this board scrape when bounded.
        """
        if self.max_duration_seconds is None or self.max_duration_seconds <= 0:
            return None
        return time.monotonic() + self.max_duration_seconds

    @staticmethod
    def _remaining_timeout(deadline: float | None, default_timeout: float) -> float | None:
        """
        Clamps a request timeout against the remaining board deadline, returning None once expired.
        """
        if deadline is None:
            return default_timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        return min(default_timeout, remaining)

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrape jobs for a Workday tenant or structured Workday slug within configured limits and deadline.
        """
        raw_slug = (scraper_input.search_term or "").strip()
        if not raw_slug:
            return JobResponse(jobs=[])

        tenant, candidates = self.parse_workday_slug(raw_slug)
        if not tenant or not candidates:
            return JobResponse(jobs=[])

        results_wanted = scraper_input.results_wanted or 100
        configured_request_timeout = min(
            float(self.request_timeout),
            float(getattr(scraper_input, "request_timeout", self.request_timeout)),
        )
        deadline = self._compute_deadline()

        active_host = ""
        active_site = ""
        first_page_postings: list[dict] = []

        for host, site_path in candidates:
            probe_timeout = self._remaining_timeout(deadline, configured_request_timeout)
            if probe_timeout is None:
                log.warning(f"[workday:{tenant}] Reached board deadline ({self.max_duration_seconds}s) during host probes")
                return JobResponse(jobs=[])

            list_url = f"https://{host}/wday/cxs/{tenant}/{site_path}/jobs"
            try:
                response = self.session.post(
                    list_url,
                    json={"limit": WORKDAY_PAGE_SIZE, "offset": 0, "searchText": ""},
                    timeout=probe_timeout,
                )
                if response.status_code == 429:
                    log.warning(f"[workday:{tenant}] Rate limited (HTTP 429) on {host}")
                    return JobResponse(jobs=[])
                if response.status_code == 200:
                    payload = response.json()
                    postings = payload.get("jobPostings") or []
                    if postings:
                        active_host = host
                        active_site = site_path
                        first_page_postings = postings
                        break
            except Exception as probe_err:
                log.debug(f"[workday:{tenant}] Probe {host}/{site_path} failed: {type(probe_err).__name__}")
                continue

        if not active_host:
            return JobResponse(jobs=[])

        jobs: list[JobPost] = []
        seen_paths: set[str] = set()
        scanned_count = 0
        offset = 0
        current_postings = first_page_postings
        stop_scraping = False

        while current_postings and len(jobs) < results_wanted and scanned_count < results_wanted and not stop_scraping:
            for posting in current_postings:
                if len(jobs) >= results_wanted or scanned_count >= results_wanted:
                    break

                path = posting.get("externalPath")
                if not path or path in seen_paths:
                    continue
                seen_paths.add(path)
                scanned_count += 1

                location_name = posting.get("locationsText") or "Remote"
                is_remote = "remote" in location_name.lower()
                if self.location_filter is not None and not self.location_filter(location_name, is_remote):
                    continue

                detail_req_timeout = self._remaining_timeout(deadline, float(self.detail_timeout))
                if detail_req_timeout is None:
                    log.warning(
                        f"[workday:{tenant}] Reached board deadline ({self.max_duration_seconds}s); "
                        f"returning {len(jobs)} jobs collected so far"
                    )
                    stop_scraping = True
                    break

                job_post, was_rate_limited = self._build_job_post(
                    active_host,
                    tenant,
                    active_site,
                    posting,
                    path,
                    timeout=detail_req_timeout,
                )
                if was_rate_limited:
                    log.warning(f"[workday:{tenant}] Rate limited (HTTP 429) on detail fetch; stopping board")
                    stop_scraping = True
                    break
                jobs.append(job_post)

            if stop_scraping or len(jobs) >= results_wanted or scanned_count >= results_wanted or len(current_postings) < WORKDAY_PAGE_SIZE:
                break

            page_timeout = self._remaining_timeout(deadline, configured_request_timeout)
            if page_timeout is None:
                log.warning(
                    f"[workday:{tenant}] Reached board deadline ({self.max_duration_seconds}s) before next page; "
                    f"returning {len(jobs)} jobs collected so far"
                )
                break

            offset += len(current_postings)
            list_url = f"https://{active_host}/wday/cxs/{tenant}/{active_site}/jobs"
            try:
                next_resp = self.session.post(
                    list_url,
                    json={"limit": WORKDAY_PAGE_SIZE, "offset": offset, "searchText": ""},
                    timeout=page_timeout,
                )
                if next_resp.status_code != 200:
                    break
                current_postings = next_resp.json().get("jobPostings") or []
            except Exception:
                break

        return JobResponse(jobs=jobs)

    def _build_job_post(
        self,
        host: str,
        tenant: str,
        site_path: str,
        posting: dict,
        path: str,
        timeout: float | None = None,
    ) -> tuple[JobPost, bool]:
        """
        Hydrates job detail description and builds a normalized Workday JobPost along with a 429 flag.
        """
        job_id = ""
        description_text = ""
        job_url = f"https://{host}/en-US/{site_path}{path}"
        detail_url = f"https://{host}/wday/cxs/{tenant}/{site_path}{path}"
        effective_timeout = float(self.detail_timeout if timeout is None else timeout)

        try:
            detail_resp = self.session.get(detail_url, timeout=effective_timeout)
            if detail_resp.status_code == 429:
                location_name = posting.get("locationsText") or "Remote"
                fallback_id = path.split("_")[-1] if "_" in path else path.split("/")[-1]
                return (
                    JobPost(
                        id=str(fallback_id),
                        title=(posting.get("title") or "").strip(),
                        company_name=tenant.capitalize(),
                        job_url=job_url,
                        location=Location(country=location_name),
                        description="",
                        is_remote="remote" in location_name.lower(),
                    ),
                    True,
                )
            if detail_resp.status_code == 200:
                detail_data = detail_resp.json()
                info = detail_data.get("jobPostingInfo", {})
                job_id = str(info.get("id") or "")
                if info.get("externalUrl"):
                    job_url = info["externalUrl"]
                desc_html = info.get("jobDescription", "")
                if desc_html:
                    soup = BeautifulSoup(desc_html, "html.parser")
                    description_text = soup.get_text(separator=" ", strip=True)
        except Exception as scrape_error:
            log.debug(f"[workday] Detail fetch skipped: {type(scrape_error).__name__}: {scrape_error}")

        if not job_id:
            job_id = path.split("_")[-1] if "_" in path else path.split("/")[-1]

        location_name = posting.get("locationsText") or "Remote"

        return (
            JobPost(
                id=str(job_id),
                title=(posting.get("title") or "").strip(),
                company_name=tenant.capitalize(),
                job_url=job_url,
                location=Location(country=location_name),
                description=description_text,
                is_remote="remote" in location_name.lower(),
            ),
            False,
        )
