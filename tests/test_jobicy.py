import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site, CompensationInterval
from jobspy.jobicy import Jobicy


class TestJobicyScraper(unittest.TestCase):
    """
    Unit tests for the Jobicy remote jobs JSON API scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Jobicy()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_compensation(self):
        """
        Verify Jobicy parses job metadata, date, and salary bounds correctly.
        """
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "jobs": [
                {
                    "id": 5544,
                    "url": "https://jobicy.com/jobs/5544-staff-go",
                    "jobTitle": "Staff Go Engineer",
                    "companyName": "CloudBase",
                    "jobGeo": "Anywhere",
                    "jobDescription": "<p>High throughput systems.</p>",
                    "pubDate": "2026-12-17 14:00:00",
                    "salaryMin": 130000,
                    "salaryMax": 160000,
                    "salaryCurrency": "USD",
                    "salaryPeriod": "yearly",
                }
            ]
        }
        self.mock_session.get.return_value = mock_response

        response = self.scraper.scrape(ScraperInput(site_type=[Site.JOBICY], results_wanted=10))
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "5544")
        self.assertEqual(job.title, "Staff Go Engineer")
        self.assertEqual(job.company_name, "CloudBase")
        self.assertTrue(job.is_remote)
        self.assertEqual(job.date_posted, date(2026, 12, 17))
        self.assertIsNotNone(job.compensation)
        self.assertEqual(job.compensation.interval, CompensationInterval.YEARLY)
        self.assertEqual(job.compensation.min_amount, 130000.0)
        self.assertEqual(job.compensation.max_amount, 160000.0)
        self.assertEqual(job.compensation.currency, "USD")

    def test_scrape_network_exception_returns_empty(self):
        """
        Verify network exceptions return empty JobResponse cleanly.
        """
        self.mock_session.get.side_effect = ConnectionError("network down")
        response = self.scraper.scrape(ScraperInput(site_type=[Site.JOBICY], results_wanted=10))
        self.assertEqual(response.jobs, [])
