import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site, CompensationInterval
from jobspy.landingjobs import LandingJobs


class TestLandingJobsScraper(unittest.TestCase):
    """
    Unit tests for the Landing.jobs public JSON API scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = LandingJobs()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_relocation_and_salary(self):
        """
        Verify LandingJobs parses JSON payload, relocation flag, salary, and publication date.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = [
            {
                "id": 19066,
                "title": "Senior Backend Engineer",
                "url": "https://landing.jobs/at/acme/senior-backend",
                "published_at": "2026-12-18T09:00:00Z",
                "remote": True,
                "relocation_paid": True,
                "currency_code": "EUR",
                "gross_salary_low": 65000,
                "gross_salary_high": 85000,
                "role_description": "<p>Build Go services.</p>",
                "main_requirements": "<ul><li>5 years Go</li></ul>",
                "locations": [{"city": "Lisbon", "country_code": "PT"}],
            }
        ]
        self.mock_session.get.return_value = mock_response

        response = self.scraper.scrape(ScraperInput(site_type=[Site.LANDING_JOBS], results_wanted=10))
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "19066")
        self.assertEqual(job.title, "Senior Backend Engineer")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 18))
        self.assertIn("Visa Sponsorship / Relocation Paid: Yes", job.description)
        self.assertIsNotNone(job.compensation)
        self.assertEqual(job.compensation.interval, CompensationInterval.YEARLY)
        self.assertEqual(job.compensation.currency, "EUR")
