import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.arbeitnow import Arbeitnow


class TestArbeitnowScraper(unittest.TestCase):
    """
    Unit tests for the Arbeitnow public job board API scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Arbeitnow()
        self.scraper.session = self.mock_session

    def test_scrape_success_paginates_and_marks_remote_or_visa(self):
        """
        Verify Arbeitnow parses remote and visa-sponsored listings and stops cleanly when empty.
        """
        page_one = Mock(status_code=200)
        page_one.json.return_value = {
            "data": [
                {
                    "slug": "go-eng-1",
                    "company_name": "EuroTech",
                    "title": "Go Backend Engineer",
                    "description": "<p>Kubernetes &amp; Go</p>",
                    "remote": True,
                    "url": "https://www.arbeitnow.com/jobs/companies/eurotech/go-eng-1",
                    "tags": ["Software Development", "Remote"],
                    "location": "Berlin",
                    "created_at": 1766016000,
                },
                {
                    "slug": "visa-eng-2",
                    "company_name": "VisaCorp",
                    "title": "Platform Engineer",
                    "description": "<p>Relocation and visa sponsorship offered.</p>",
                    "remote": False,
                    "url": "https://www.arbeitnow.com/jobs/companies/visacorp/visa-eng-2",
                    "tags": ["visa sponsorship"],
                    "location": "Munich",
                    "created_at": 1766016000,
                },
            ],
            "links": {"next": None},
        }
        self.mock_session.get.return_value = page_one

        response = self.scraper.scrape(ScraperInput(site_type=[Site.ARBEITNOW], results_wanted=10))
        self.assertEqual(len(response.jobs), 2)
        self.assertTrue(response.jobs[0].is_remote)
        self.assertFalse(response.jobs[1].is_remote)
        self.assertIn("Visa Sponsorship", response.jobs[1].description)
        self.assertEqual(response.jobs[0].date_posted, date.fromtimestamp(1766016000))

    def test_scrape_http_error_returns_empty(self):
        """
        Verify HTTP errors return empty JobResponse cleanly.
        """
        self.mock_session.get.return_value = Mock(status_code=500)
        response = self.scraper.scrape(ScraperInput(site_type=[Site.ARBEITNOW], results_wanted=5))
        self.assertEqual(response.jobs, [])
