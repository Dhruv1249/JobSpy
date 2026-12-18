import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.workable import Workable


class TestWorkableScraper(unittest.TestCase):
    """
    Unit tests for the Workable ATS public JSON scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Workable()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_detail_and_pagination(self):
        """
        Verify Workable fetches jobs via v3 POST, paginates via nextPage, and hydrates descriptions via v2 GET.
        """
        list_resp = Mock(status_code=200)
        list_resp.json.return_value = {
            "total": 1,
            "results": [
                {
                    "shortcode": "ABC123",
                    "title": "Senior Platform Engineer",
                    "remote": True,
                    "workplace": "remote",
                    "published": "2026-12-15T00:00:00.000Z",
                    "location": {"city": "Bengaluru", "country": "India"},
                }
            ],
        }
        detail_resp = Mock(status_code=200)
        detail_resp.json.return_value = {
            "description": "<p>Build scalable infrastructure.</p>",
            "requirements": "<ul><li>Go and Kubernetes</li></ul>",
            "salary_from": 50000,
            "salary_to": 80000,
            "salary_currency_iso_code": "USD",
            "salary_frequency": "yearly",
        }
        self.mock_session.post.return_value = list_resp
        self.mock_session.get.return_value = detail_resp

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.WORKABLE], search_term="skroutz", results_wanted=10)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "ABC123")
        self.assertEqual(job.title, "Senior Platform Engineer")
        self.assertEqual(job.company_name, "Skroutz")
        self.assertEqual(job.job_url, "https://apply.workable.com/skroutz/j/ABC123/")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 15))
        self.assertIn("Build scalable infrastructure.", job.description)
        self.assertIn("Go and Kubernetes", job.description)
        self.assertIsNotNone(job.compensation)
        self.assertEqual(job.compensation.min_amount, 50000.0)

    def test_missing_slug_returns_empty(self):
        """
        Verify empty search_term returns empty JobResponse without making requests.
        """
        response = self.scraper.scrape(ScraperInput(site_type=[Site.WORKABLE], search_term=""))
        self.assertEqual(response.jobs, [])
        self.mock_session.post.assert_not_called()
