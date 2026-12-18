"""
Workday ATS job board scraper supporting multi-shard myworkdayjobs and myworkdaysite portals.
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

log = create_logger("workday")

WORKDAY_PAGE_SIZE = 20
WORKDAY_FALLBACK_SITE_PATHS = [
    "External",
    "External_Career_Site",
    "Careers",
    "external_experienced",
]


class Workday(Scraper):
    """
    Scraper for Workday careers site JSON API across wdN shards and custom career site paths.
    """

    def __init__(
        self,
        proxies: list[str] | str | None = None,
        ca_cert: str | None = None,
        user_agent: str | None = None,
    ):
        """
        Initialize Workday scraper with JSON-accepting headers.
        """
        super().__init__(Site.WORKDAY, proxies=proxies, ca_cert=ca_cert, user_agent=user_agent)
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

    def scrape(self, scraper_input: ScraperInput) -> JobResponse:
        """
        Scrape jobs for a Workday tenant or structured Workday slug up to results_wanted.
        """
        raw_slug = (scraper_input.search_term or "").strip()
        if not raw_slug:
            return JobResponse(jobs=[])

        tenant, candidates = self.parse_workday_slug(raw_slug)
        if not tenant or not candidates:
            return JobResponse(jobs=[])

        results_wanted = scraper_input.results_wanted or 100
        request_timeout = getattr(scraper_input, "request_timeout", 30)

        active_host = ""
        active_site = ""
        first_page_postings: list[dict] = []

        for host, site_path in candidates:
            list_url = f"https://{host}/wday/cxs/{tenant}/{site_path}/jobs"
            try:
                response = self.session.post(
                    list_url,
                    json={"limit": WORKDAY_PAGE_SIZE, "offset": 0, "searchText": ""},
                    timeout=request_timeout,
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
        offset = 0
        current_postings = first_page_postings

        while current_postings and len(jobs) < results_wanted:
            for posting in current_postings:
                path = posting.get("externalPath")
                if not path or path in seen_paths:
                    continue
                seen_paths.add(path)

                job_post = self._build_job_post(active_host, tenant, active_site, posting, path)
                jobs.append(job_post)
                if len(jobs) >= results_wanted:
                    break

            if len(jobs) >= results_wanted or len(current_postings) < WORKDAY_PAGE_SIZE:
                break

            offset += len(current_postings)
            list_url = f"https://{active_host}/wday/cxs/{tenant}/{active_site}/jobs"
            try:
                next_resp = self.session.post(
                    list_url,
                    json={"limit": WORKDAY_PAGE_SIZE, "offset": offset, "searchText": ""},
                    timeout=request_timeout,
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
    ) -> JobPost:
        """
        Hydrates job detail description and builds a normalized Workday JobPost.
        """
        job_id = ""
        description_text = ""
        job_url = f"https://{host}/en-US/{site_path}{path}"
        detail_url = f"https://{host}/wday/cxs/{tenant}/{site_path}{path}"

        try:
            detail_resp = self.session.get(detail_url, timeout=15)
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

        return JobPost(
            id=str(job_id),
            title=(posting.get("title") or "").strip(),
            company_name=tenant.capitalize(),
            job_url=job_url,
            location=Location(country=location_name),
            description=description_text,
            is_remote="remote" in location_name.lower(),
        )
