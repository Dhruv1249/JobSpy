import unittest
from unittest.mock import Mock
from jobspy.model import ScraperInput, Site
from jobspy.internshala import Internshala


class TestInternshalaScraper(unittest.TestCase):
    """
    Unit tests for the Internshala India jobs and internships scraper.
    """

    def setUp(self):
        self.mock_session = Mock()
        self.scraper = Internshala()
        self.scraper.session = self.mock_session

    def test_scrape_success_parses_cards_and_detail(self):
        """
        Verify Internshala parses .individual_internship cards and fetches full detail description.
        """
        list_html = """<html><body>
            <div class="individual_internship" internshipid="3354401" data-href="/job/detail/sde-1">
                <a class="job-title-href" href="/job/detail/sde-1">Software Developer</a>
                <p class="company-name">Embolo Tech</p>
                <div class="locations"><a>Bengaluru</a></div>
            </div>
        </body></html>"""
        detail_html = """<html><body>
            <div class="internship_details"><p>Build Python and React web apps.</p></div>
        </body></html>"""
        self.mock_session.get.side_effect = [
            Mock(status_code=200, text=list_html),
            Mock(status_code=200, text=detail_html),
        ]

        response = self.scraper.scrape(
            ScraperInput(site_type=[Site.INTERNSHALA], search_term="software engineer", results_wanted=5)
        )
        self.assertEqual(len(response.jobs), 1)
        job = response.jobs[0]
        self.assertEqual(job.id, "3354401")
        self.assertEqual(job.title, "Software Developer")
        self.assertEqual(job.company_name, "Embolo Tech")
        self.assertEqual(job.location.display_location(), "Bengaluru, India")
        self.assertEqual(job.job_url, "https://internshala.com/job/detail/sde-1")
        self.assertIn("Build Python and React web apps.", job.description)
