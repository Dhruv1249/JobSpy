import unittest
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.builtin import BuiltIn


class TestBuiltInScraper(unittest.TestCase):
    """
    Unit tests for the BuiltIn tech job board scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = BuiltIn()
        self.scraper.session = self.mock_session

    def test_scrape_success_parses_data_id_cards(self):
        """
        Verify scrape parses BuiltIn div[data-id="job-card"] markup cleanly.
        """
        html_content = """<html>
            <body>
                <div id="job-card-101" data-id="job-card">
                    <a data-id="company-title" href="/company/docker">Docker</a>
                    <a data-id="job-card-title" href="/job/devops-engineer/101">DevOps Engineer</a>
                    <span class="font-barlow">Remote</span>
                    <div>Build container orchestration systems.</div>
                </div>
            </body>
        </html>"""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = html_content
        mock_response.content = html_content.encode("utf-8")
        self.mock_session.get.return_value = mock_response

        scraper_input = ScraperInput(
            site_type=[Site.BUILTIN],
            search_term="DevOps",
            is_remote=True,
            results_wanted=1,
        )
        response = self.scraper.scrape(scraper_input)

        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.title, "DevOps Engineer")
        self.assertEqual(job.company_name, "Docker")
        self.assertEqual(job.job_url, "https://builtin.com/job/devops-engineer/101")
        self.assertTrue(job.is_remote)

    def test_scrape_http_error_returns_empty(self):
        """
        Verify HTTP error returns empty JobResponse.
        """
        self.mock_session.get.return_value = Mock(status_code=403)
        response = self.scraper.scrape(ScraperInput(site_type=[Site.BUILTIN], results_wanted=5))
        self.assertEqual(response.jobs, [])
