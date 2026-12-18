import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.microsoft import (
    Microsoft,
    MICROSOFT_PCSX_SEARCH_URL,
    MICROSOFT_PCSX_DETAIL_URL,
)


class TestMicrosoftScraper(unittest.TestCase):
    """
    Unit tests for the Microsoft Eightfold PCSX jobspy scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Microsoft()
        self.scraper.session = self.mock_session

    def test_scrape_success_with_detail_hydration(self):
        """
        Verify scrape fetches PCSX search results and hydrates job descriptions from detail endpoint.
        """
        search_resp = Mock(status_code=200)
        search_resp.json.return_value = {
            "status": 200,
            "data": {
                "positions": [
                    {
                        "id": 1970393556994919,
                        "name": "Software Engineer II",
                        "locations": ["India, Telangana, Hyderabad"],
                        "postedTs": 1767225600,
                        "workLocationOption": "onsite",
                        "positionUrl": "/careers/job/1970393556994919",
                    }
                ]
            },
        }
        detail_resp = Mock(status_code=200)
        detail_resp.json.return_value = {
            "status": 200,
            "data": {
                "jobDescription": "<p>Building Azure Platform Services</p>",
                "publicUrl": "https://apply.careers.microsoft.com/careers/job/1970393556994919",
            },
        }
        self.mock_session.get.side_effect = [search_resp, detail_resp]

        scraper_input = ScraperInput(
            site_type=[Site.MICROSOFT],
            search_term="Software",
            location="India",
            results_wanted=1,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "1970393556994919")
        self.assertEqual(job.title, "Software Engineer II")
        self.assertEqual(job.company_name, "Microsoft")
        self.assertEqual(job.job_url, "https://apply.careers.microsoft.com/careers/job/1970393556994919")
        self.assertEqual(job.location.display_location(), "India, Telangana, Hyderabad")
        self.assertIn("Building Azure Platform Services", job.description)
        self.assertEqual(job.date_posted, date.fromtimestamp(1767225600))
        self.assertEqual(self.mock_session.get.call_args_list[0].args[0], MICROSOFT_PCSX_SEARCH_URL)
        self.assertEqual(self.mock_session.get.call_args_list[1].args[0], MICROSOFT_PCSX_DETAIL_URL)

    def test_remote_search_uses_global_location(self):
        """
        Verify remote searches do not force India location filter when location is unset.
        """
        search_resp = Mock(status_code=200)
        search_resp.json.return_value = {"data": {"positions": []}}
        self.mock_session.get.return_value = search_resp

        scraper_input = ScraperInput(
            site_type=[Site.MICROSOFT],
            search_term="backend engineer",
            is_remote=True,
            results_wanted=10,
        )
        self.scraper.scrape(scraper_input)

        params = self.mock_session.get.call_args.kwargs["params"]
        self.assertEqual(params["location"], "")
        self.assertEqual(params["domain"], "microsoft.com")
