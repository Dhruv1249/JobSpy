import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.rippling import Rippling


class TestRipplingScraper(unittest.TestCase):
    """
    Unit tests for the Rippling ATS public JSON scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Rippling()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_detail_hydration(self):
        """
        Verify Rippling fetches board jobs and hydrates descriptions and dates from detail endpoint.
        """
        list_resp = Mock(status_code=200)
        list_resp.json.return_value = [
            {
                "uuid": "job-uuid-1",
                "name": "Staff Backend Engineer",
                "url": "https://ats.rippling.com/acme/jobs/job-uuid-1",
                "workLocation": {"label": "Remote - India", "id": "remote-in"},
            }
        ]
        detail_resp = Mock(status_code=200)
        detail_resp.json.return_value = {
            "uuid": "job-uuid-1",
            "name": "Staff Backend Engineer",
            "companyName": "Acme Corp",
            "createdOn": "2026-12-16T08:00:00Z",
            "workLocations": ["Remote - India"],
            "description": {"role": "<p>Build distributed Go systems.</p>"},
        }
        self.mock_session.get.side_effect = [list_resp, detail_resp]

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.RIPPLING], search_term="acme", results_wanted=10)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "job-uuid-1")
        self.assertEqual(job.title, "Staff Backend Engineer")
        self.assertEqual(job.company_name, "Acme Corp")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 16))
        self.assertIn("Build distributed Go systems.", job.description)

    def test_missing_slug_returns_empty(self):
        """
        Verify empty search_term returns empty JobResponse cleanly.
        """
        response = self.scraper.scrape(ScraperInput(site_type=[Site.RIPPLING], search_term=""))
        self.assertEqual(response.jobs, [])
        self.mock_session.get.assert_not_called()
