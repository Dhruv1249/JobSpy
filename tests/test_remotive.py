import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.remotive import Remotive


class TestRemotiveScraper(unittest.TestCase):
    """
    Unit tests for the Remotive public API scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Remotive()
        self.scraper.session = self.mock_session

    def test_scrape_success(self):
        """
        Verify Remotive parses remote dev jobs with location, date, and description.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "jobs": [
                {
                    "id": 901,
                    "url": "https://remotive.com/remote-jobs/software-dev/backend-eng-901",
                    "title": "Senior Backend Engineer",
                    "company_name": "Acme Remote",
                    "publication_date": "2026-12-18T10:15:00",
                    "candidate_required_location": "Worldwide",
                    "salary": "$120k - $150k",
                    "description": "<p>Build distributed Go services.</p>",
                    "tags": ["golang", "postgres"],
                }
            ]
        }
        self.mock_session.get.return_value = mock_response

        response = self.scraper.scrape(ScraperInput(site_type=[Site.REMOTIVE], results_wanted=10))
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "901")
        self.assertEqual(job.title, "Senior Backend Engineer")
        self.assertEqual(job.company_name, "Acme Remote")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 18))
        self.assertIn("Build distributed Go services.", job.description)

    def test_scrape_http_error_returns_empty(self):
        """
        Verify non-200 HTTP response returns empty JobResponse.
        """
        self.mock_session.get.return_value = Mock(status_code=503)
        response = self.scraper.scrape(ScraperInput(site_type=[Site.REMOTIVE], results_wanted=10))
        self.assertEqual(response.jobs, [])
