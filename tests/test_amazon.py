import unittest
from datetime import date
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.amazon import Amazon, AMAZON_MAX_PAGE_SIZE


class TestAmazonScraper(unittest.TestCase):
    """
    Unit tests for the Amazon jobspy scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Amazon()
        self.scraper.session = self.mock_session

    def test_scrape_success(self):
        """
        Verify scrape fetches and parses jobs correctly from Amazon Jobs API.
        """
        json_data = {
            "jobs": [
                {
                    "id_icims": "amz-999",
                    "title": "Software Development Engineer",
                    "job_path": "/jobs/amz-999/sde-1",
                    "location": "Bengaluru, IND",
                    "description": "Building AWS Cloud Services...",
                    "posted_date": "December 10, 2026",
                }
            ]
        }
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = json_data
        self.mock_session.get.return_value = mock_response

        scraper_input = ScraperInput(
            site_type=[Site.AMAZON],
            search_term="Software",
            results_wanted=1,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "amz-999")
        self.assertEqual(job.title, "Software Development Engineer")
        self.assertEqual(job.company_name, "Amazon")
        self.assertEqual(job.location.display_location(), "Bengaluru, IND")
        self.assertEqual(job.date_posted, date(2026, 12, 10))

    def test_scrape_null_jobs_handled(self):
        """
        Verify that Amazon scraper gracefully handles null jobs key in response without TypeError.
        """
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"jobs": None}
        self.mock_session.get.return_value = mock_response

        scraper_input = ScraperInput(
            site_type=[Site.AMAZON],
            search_term="Software",
            results_wanted=1,
        )
        response = self.scraper.scrape(scraper_input)
        self.assertEqual(len(response.jobs), 0)

    def test_scrape_india_country_mapping(self):
        """
        Verify that Amazon scraper maps India location to country=IND via query params.
        """
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"jobs": []}
        self.mock_session.get.return_value = mock_response

        scraper_input = ScraperInput(
            site_type=[Site.AMAZON],
            search_term="C++ Engineer",
            location="India",
            results_wanted=10,
        )
        self.scraper.scrape(scraper_input)

        params = self.mock_session.get.call_args.kwargs.get("params", {})
        self.assertEqual(params.get("country"), "IND")
        self.assertEqual(params.get("base_query"), "C++ Engineer")
        self.assertEqual(params.get("result_limit"), 10)

    def test_scrape_remote_query_mapping(self):
        """
        Verify that Amazon scraper appends remote keyword when is_remote is requested.
        """
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"jobs": []}
        self.mock_session.get.return_value = mock_response

        scraper_input = ScraperInput(
            site_type=[Site.AMAZON],
            search_term="Backend Developer",
            is_remote=True,
            results_wanted=10,
        )
        self.scraper.scrape(scraper_input)

        params = self.mock_session.get.call_args.kwargs.get("params", {})
        self.assertIn("remote", params.get("base_query", "").lower())

    def test_scrape_paginates_above_api_limit(self):
        """
        Verify that results_wanted above 100 caps result_limit at 100 and paginates with offset.
        """
        page_one = [
            {
                "id_icims": f"id-{i}",
                "title": f"Engineer {i}",
                "job_path": f"/jobs/id-{i}",
                "location": "Hyderabad, IND",
            }
            for i in range(AMAZON_MAX_PAGE_SIZE)
        ]
        page_two = [
            {
                "id_icims": f"id-{100 + i}",
                "title": f"Engineer {100 + i}",
                "job_path": f"/jobs/id-{100 + i}",
                "location": "Bengaluru, IND",
            }
            for i in range(25)
        ]
        resp_one = Mock(status_code=200)
        resp_one.json.return_value = {"jobs": page_one}
        resp_two = Mock(status_code=200)
        resp_two.json.return_value = {"jobs": page_two}
        self.mock_session.get.side_effect = [resp_one, resp_two]

        scraper_input = ScraperInput(
            site_type=[Site.AMAZON],
            search_term="Backend Engineer",
            location="India",
            results_wanted=150,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 125)
        first_params = self.mock_session.get.call_args_list[0].kwargs["params"]
        second_params = self.mock_session.get.call_args_list[1].kwargs["params"]
        self.assertEqual(first_params["result_limit"], 100)
        self.assertEqual(first_params["offset"], 0)
        self.assertEqual(second_params["result_limit"], 50)
        self.assertEqual(second_params["offset"], 100)
