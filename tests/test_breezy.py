import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.breezy import Breezy


class TestBreezyScraper(unittest.TestCase):
    """
    Unit tests for the BreezyHR ATS public JSON feed scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Breezy()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_html_description(self):
        """
        Verify Breezy parses board JSON feed and hydrates job description from posting HTML.
        """
        json_resp = Mock(status_code=200)
        json_resp.json.return_value = [
            {
                "id": "brz-101",
                "name": "Platform Engineer",
                "url": "https://acme.breezy.hr/p/brz-101-platform-engineer",
                "published_date": "2026-12-15T12:00:00.000Z",
                "department": "Engineering",
                "salary": "$130k - $160k",
                "company": {"name": "Acme Inc"},
                "location": {"name": "Remote", "is_remote": True},
            }
        ]
        html_resp = Mock(status_code=200)
        html_resp.text = "<html><body><div class='description'><p>Manage Kubernetes clusters.</p></div></body></html>"
        self.mock_session.get.side_effect = [json_resp, html_resp]

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.BREEZY], search_term="acme", results_wanted=10)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "brz-101")
        self.assertEqual(job.title, "Platform Engineer")
        self.assertEqual(job.company_name, "Acme Inc")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 15))
        self.assertIn("Manage Kubernetes clusters.", job.description)

    def test_http_error_returns_empty(self):
        """
        Verify HTTP error from Breezy board feed returns empty JobResponse.
        """
        self.mock_session.get.return_value = Mock(status_code=404)
        response = self.scraper.scrape(ScraperInput(site_type=[Site.BREEZY], search_term="missing"))
        self.assertEqual(response.jobs, [])
