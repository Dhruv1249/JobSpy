import unittest
from unittest.mock import Mock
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
