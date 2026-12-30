import unittest
from unittest.mock import Mock, patch
from jobspy.model import ScraperInput, Site
from jobspy.workday import Workday


class TestWorkdayScraper(unittest.TestCase):
    """
    Unit tests for the Workday direct jobspy scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Workday()
        self.scraper.session = self.mock_session

    def test_default_session_disables_retry_after_header(self):
        """
        Verify Workday default HTTP session disables Retry-After sleeping and caps retry backoff.
        """
        fresh_scraper = Workday()
        https_adapter = fresh_scraper.session.get_adapter("https://example.myworkdayjobs.com")
        retry_config = https_adapter.max_retries
        self.assertFalse(retry_config.respect_retry_after_header)
        self.assertLessEqual(retry_config.backoff_max, 15.0)
        self.assertEqual(retry_config.total, 2)

    def test_scrape_structured_slug_success(self):
        """
        Verify scrape resolves structured Workday host and site path from encoded slug.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "total": 1,
            "jobPostings": [
                {
                    "title": "Principal Engineer",
                    "externalPath": "/job/Boston/Principal-Engineer_JR123",
                    "locationsText": "Boston, MA",
                    "postedOn": "Posted Today",
                }
            ],
        }
        detail_response = Mock(status_code=200)
        detail_response.json.return_value = {
            "jobPostingInfo": {
                "id": "JR123",
                "jobDescription": "<p>Write java...</p>",
                "externalUrl": "https://salesforce.wd12.myworkdayjobs.com/en-US/external_career_site/job/Boston/Principal-Engineer_JR123",
            }
        }
        self.mock_session.post.return_value = mock_response
        self.mock_session.get.return_value = detail_response

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="salesforce.wd12.myworkdayjobs.external_career_site",
            results_wanted=1,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "JR123")
        self.assertEqual(job.title, "Principal Engineer")
        self.assertEqual(job.company_name, "Salesforce")
        self.assertIn("salesforce.wd12.myworkdayjobs.com", job.job_url)
        self.assertEqual(job.location.display_location(), "Boston, MA")
        self.assertIn("Write java", job.description)
        posted_url = self.mock_session.post.call_args.args[0]
        self.assertEqual(
            posted_url,
            "https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/external_career_site/jobs",
        )

    def test_scrape_stops_immediately_on_429(self):
        """
        Verify Workday scraper bails out on HTTP 429 without hammering additional candidate paths.
        """
        rate_limited = Mock(status_code=429)
        self.mock_session.post.return_value = rate_limited

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="nvidia",
            results_wanted=5,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(response.jobs, [])
        self.assertEqual(self.mock_session.post.call_count, 1)

    def test_scrape_skips_detail_fetch_for_out_of_scope_locations(self):
        """
        Verify detail GET requests are skipped for postings rejected by location_filter.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "total": 2,
            "jobPostings": [
                {
                    "title": "Store Associate",
                    "externalPath": "/job/Ohio/Store-Associate_JR1",
                    "locationsText": "Columbus, OH",
                },
                {
                    "title": "Backend Engineer",
                    "externalPath": "/job/Bengaluru/Backend-Engineer_JR2",
                    "locationsText": "Bengaluru, India",
                },
            ],
        }
        detail_response = Mock(status_code=200)
        detail_response.json.return_value = {
            "jobPostingInfo": {
                "id": "JR2",
                "jobDescription": "<p>Build Go services</p>",
            }
        }
        self.mock_session.post.return_value = mock_response
        self.mock_session.get.return_value = detail_response

        filtered_scraper = Workday(
            location_filter=lambda location, is_remote: "india" in location.lower() or is_remote,
            request_timeout=12,
            detail_timeout=8,
        )
        filtered_scraper.session = self.mock_session

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="acme.wd5.myworkdayjobs.careers",
            results_wanted=20,
        )
        response = filtered_scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        self.assertEqual(response.jobs[0].id, "JR2")
        self.assertEqual(self.mock_session.get.call_count, 1)
        self.assertIn("JR2", self.mock_session.get.call_args.args[0])
        self.assertLessEqual(self.mock_session.post.call_args.kwargs["timeout"], 12.0)
        self.assertLessEqual(self.mock_session.get.call_args.kwargs["timeout"], 8.0)

    def test_scrape_caps_scanned_postings_when_all_filtered_out(self):
        """
        Verify pagination stops once results_wanted postings have been scanned even with zero matches.
        """
        page_one = Mock(status_code=200)
        page_one.json.return_value = {
            "jobPostings": [
                {
                    "title": f"Role {index}",
                    "externalPath": f"/job/US/Role_{index}",
                    "locationsText": "Dallas, TX",
                }
                for index in range(20)
            ]
        }
        page_two = Mock(status_code=200)
        page_two.json.return_value = {
            "jobPostings": [
                {
                    "title": f"Role {index}",
                    "externalPath": f"/job/US/Role_{index}",
                    "locationsText": "Dallas, TX",
                }
                for index in range(20, 40)
            ]
        }
        self.mock_session.post.side_effect = [page_one, page_two]

        filtered_scraper = Workday(location_filter=lambda location, is_remote: False)
        filtered_scraper.session = self.mock_session

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="acme.wd5.myworkdayjobs.careers",
            results_wanted=20,
        )
        response = filtered_scraper.scrape(scraper_input)

        self.assertEqual(response.jobs, [])
        self.assertEqual(self.mock_session.post.call_count, 1)
        self.assertEqual(self.mock_session.get.call_count, 0)

    def test_scrape_stops_when_max_duration_deadline_exceeded(self):
        """
        Verify Workday scraper stops fetching detail pages once max_duration_seconds elapses.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "jobPostings": [
                {
                    "title": f"Engineer {index}",
                    "externalPath": f"/job/India/Engineer_{index}",
                    "locationsText": "Hyderabad, India",
                }
                for index in range(5)
            ]
        }
        detail_response = Mock(status_code=200)
        detail_response.json.return_value = {"jobPostingInfo": {"id": "OK", "jobDescription": "<p>Desc</p>"}}
        self.mock_session.post.return_value = mock_response
        self.mock_session.get.return_value = detail_response

        clock_ticks = iter([0.0, 0.5, 1.0, 5.0, 5.0, 5.0])
        deadline_scraper = Workday(max_duration_seconds=2.0)
        deadline_scraper.session = self.mock_session

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="acme.wd5.myworkdayjobs.careers",
            results_wanted=5,
        )
        with patch("jobspy.workday.time.monotonic", side_effect=lambda: next(clock_ticks, 10.0)):
            response = deadline_scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        self.assertEqual(self.mock_session.get.call_count, 1)

    def test_scrape_stops_detail_fetches_on_detail_429(self):
        """
        Verify HTTP 429 on a detail request aborts remaining detail fetches for the board.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "jobPostings": [
                {
                    "title": f"Engineer {index}",
                    "externalPath": f"/job/India/Engineer_{index}",
                    "locationsText": "India",
                }
                for index in range(3)
            ]
        }
        rate_limited_detail = Mock(status_code=429)
        self.mock_session.post.return_value = mock_response
        self.mock_session.get.return_value = rate_limited_detail

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="acme.wd5.myworkdayjobs.careers",
            results_wanted=3,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(response.jobs, [])
        self.assertEqual(self.mock_session.get.call_count, 1)

    def test_scrape_skips_probes_when_deadline_already_elapsed(self):
        """
        Verify candidate host probes halt immediately when the deadline has elapsed.
        """
        deadline_scraper = Workday(max_duration_seconds=1.0)
        deadline_scraper.session = self.mock_session
        clock_ticks = iter([0.0, 2.0, 2.0])

        scraper_input = ScraperInput(
            site_type=[Site.WORKDAY],
            search_term="nvidia",
            results_wanted=5,
        )
        with patch("jobspy.workday.time.monotonic", side_effect=lambda: next(clock_ticks, 5.0)):
            response = deadline_scraper.scrape(scraper_input)

        self.assertEqual(response.jobs, [])
        self.assertEqual(self.mock_session.post.call_count, 0)
