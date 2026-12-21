import json
import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.instahyre import Instahyre


class TestInstahyreScraper(unittest.TestCase):
    """
    Unit tests for the Instahyre India product tech job board scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Instahyre()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_json_ld_detail(self):
        """
        Verify Instahyre extracts job links from listing HTML and parses JobPosting JSON-LD details.
        """
        list_html = """<html><body>
            <div class="job-card">
                <a href="https://www.instahyre.com/job-610519-backend-at-fortive-bengaluru/">Fortive - Backend Engineer</a>
            </div>
        </body></html>"""
        ld_json = {
            "@context": "https://schema.org",
            "@type": "JobPosting",
            "title": "Backend Engineer",
            "description": "<p>Design distributed APIs in Go.</p>",
            "datePosted": "2026-12-19",
            "hiringOrganization": {"name": "Fortive"},
            "jobLocation": [
                {"@type": "Place", "address": {"addressLocality": "Bengaluru", "addressCountry": "IN"}}
            ],
        }
        detail_html = f'<html><head><script type="application/ld+json">{json.dumps(ld_json)}</script></head></html>'
        self.mock_session.get.side_effect = [
            Mock(status_code=200, text=list_html),
            Mock(status_code=200, text=detail_html),
        ]

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.INSTAHYRE], search_term="backend engineer", results_wanted=5)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "610519")
        self.assertEqual(job.title, "Backend Engineer")
        self.assertEqual(job.company_name, "Fortive")
        self.assertIn("Bengaluru", job.location.display_location())
        self.assertEqual(job.date_posted, date(2026, 12, 19))
        self.assertIn("Design distributed APIs in Go.", job.description)
