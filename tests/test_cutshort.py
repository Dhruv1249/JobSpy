import json
import unittest
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site, CompensationInterval
from jobspy.cutshort import Cutshort


class TestCutshortScraper(unittest.TestCase):
    """
    Unit tests for the Cutshort India tech startup job board scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Cutshort()
        self.scraper.session = self.mock_session

    def test_scrape_success_parses_next_data_jobs(self):
        """
        Verify Cutshort extracts structured jobs, salary, skills, and remote status from __NEXT_DATA__.
        """
        next_data = {
            "props": {
                "pageProps": {
                    "dehydratedState": {
                        "queries": [
                            {
                                "state": {
                                    "data": {
                                        "data": {
                                            "pageData": {
                                                "jobs": [
                                                    {
                                                        "_id": "cs-1",
                                                        "publicUrl": "https://cutshort.io/job/go-backend-1",
                                                        "headline": "Backend Engineer (Go)",
                                                        "companyDetails": {"name": "Zirodigital"},
                                                        "locations": ["Bengaluru"],
                                                        "remoteType": "remote",
                                                        "allSkills": ["Go", "PostgreSQL"],
                                                        "sanitizedComment": "<p>Scale microservices.</p>",
                                                        "salaryRange": {
                                                            "min": 1800000,
                                                            "max": 2600000,
                                                            "currency": "INR",
                                                            "duration": "YEAR",
                                                        },
                                                    }
                                                ]
                                            }
                                        }
                                    }
                                }
                            }
                        ]
                    }
                }
            }
        }
        html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script></head></html>'
        mock_response = Mock(status_code=200, text=html)
        self.mock_session.get.return_value = mock_response

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.CUTSHORT], search_term="backend engineer", results_wanted=5)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "cs-1")
        self.assertEqual(job.title, "Backend Engineer (Go)")
        self.assertEqual(job.company_name, "Zirodigital")
        self.assertEqual(job.location.display_location(), "Bengaluru")
        self.assertTrue(job.is_remote)
        self.assertIn("Scale microservices.", job.description)
        self.assertIsNotNone(job.compensation)
        self.assertEqual(job.compensation.interval, CompensationInterval.YEARLY)
        self.assertEqual(job.compensation.currency, "INR")
