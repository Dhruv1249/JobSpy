"""
Unit tests verifying selective upstream JobSpy fixes merged for LinkedIn, Indeed, and shared utilities.
"""

import unittest
from unittest.mock import Mock
from bs4 import BeautifulSoup

from jobspy.indeed import Indeed
from jobspy.indeed.util import get_compensation, get_job_type, is_job_remote
from jobspy.linkedin import LinkedIn
from jobspy.linkedin.util import parse_job_level, parse_job_type
from jobspy.model import CompensationInterval, Country, JobType, ScraperInput, Site
from jobspy.util import convert_to_annual, currency_parser


class TestSharedParsingFixes(unittest.TestCase):
    """
    Tests hardened currency_parser and convert_to_annual behavior.
    """

    def test_currency_parser_returns_none_for_non_numeric(self):
        """
        Verify non-numeric or empty salary labels return None instead of raising ValueError.
        """
        self.assertIsNone(currency_parser(""))
        self.assertIsNone(currency_parser("Negotiable"))
        self.assertIsNone(currency_parser("Competitive"))
        self.assertEqual(currency_parser("$125,000.50"), 125000.5)

    def test_convert_to_annual_handles_missing_values_and_rounds(self):
        """
        Verify convert_to_annual ignores unknown intervals and None bounds without raising.
        """
        missing_interval = {"min_amount": 50.0, "max_amount": 60.0}
        convert_to_annual(missing_interval)
        self.assertEqual(missing_interval["min_amount"], 50.0)

        partial_hourly = {"interval": "hourly", "min_amount": 25.555, "max_amount": None}
        convert_to_annual(partial_hourly)
        self.assertEqual(partial_hourly["interval"], "yearly")
        self.assertEqual(partial_hourly["min_amount"], 53154.4)
        self.assertIsNone(partial_hourly["max_amount"])


class TestLinkedInUpstreamFixes(unittest.TestCase):
    """
    Tests LinkedIn parsing fixes ported from upstream JobSpy.
    """

    def test_parse_job_type_skips_unknown_values(self):
        """
        Verify parse_job_type returns an empty list instead of [None] for unknown employment types.
        """
        html = """
        <div>
          <h3 class="description__job-criteria-subheader">Employment type</h3>
          <span class="description__job-criteria-text description__job-criteria-text--criteria">UnmappedType</span>
        </div>
        """
        self.assertEqual(parse_job_type(BeautifulSoup(html, "html.parser")), [])

    def test_parse_job_level_lowercases_and_handles_missing(self):
        """
        Verify parse_job_level lowercases present values and returns None when omitted.
        """
        present_html = """
        <div>
          <h3 class="description__job-criteria-subheader">Seniority level</h3>
          <span class="description__job-criteria-text description__job-criteria-text--criteria">Mid-Senior level</span>
        </div>
        """
        self.assertEqual(parse_job_level(BeautifulSoup(present_html, "html.parser")), "mid-senior level")
        self.assertIsNone(parse_job_level(BeautifulSoup("<div></div>", "html.parser")))

    def test_parse_salary_from_detail_page(self):
        """
        Verify structured LinkedIn detail-page salary ranges preserve cents, currency, and interval.
        """
        parsed = LinkedIn._parse_salary(" $117,000.25/yr - $234,000.75/yr ")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.interval, CompensationInterval.YEARLY)
        self.assertEqual(parsed.min_amount, 117000.25)
        self.assertEqual(parsed.max_amount, 234000.75)
        self.assertEqual(parsed.currency, "USD")

        inr_parsed = LinkedIn._parse_salary("₹1,500,000.00/yr - ₹2,500,000.00/yr")
        self.assertEqual(inr_parsed.currency, "INR")
        self.assertIsNone(LinkedIn._parse_salary("Competitive"))

    def test_process_job_handles_single_value_card_salary(self):
        """
        Verify a single-value card salary string does not raise IndexError or crash scraping.
        """
        card_html = """
        <div class="base-card">
          <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/role-123"></a>
          <span class="sr-only">Backend Engineer</span>
          <h4 class="base-search-card__subtitle"><a href="https://www.linkedin.com/company/acme">Acme</a></h4>
          <span class="job-search-card__salary-info">$120,000+</span>
          <div class="base-search-card__metadata">
            <span class="job-search-card__location">Bengaluru, Karnataka, UnlistedCountry</span>
          </div>
        </div>
        """
        card_soup = BeautifulSoup(card_html, "html.parser").find("div", class_="base-card")
        scraper = LinkedIn()
        job = scraper._process_job(card_soup, "123", full_descr=False)
        self.assertIsNotNone(job)
        self.assertIsNone(job.compensation)
        self.assertEqual(job.location.country, "UnlistedCountry")


class TestIndeedUpstreamFixes(unittest.TestCase):
    """
    Tests Indeed filter combination, TLS verification, error logging, currency, and key matching fixes.
    """

    def test_build_filters_combines_hours_old_remote_and_job_type(self):
        """
        Verify hours_old combines with is_remote, job_type, and easy_apply instead of dropping them.
        """
        scraper = Indeed()
        scraper.scraper_input = ScraperInput(
            site_type=[Site.INDEED],
            hours_old=24,
            is_remote=True,
            job_type=JobType.FULL_TIME,
            easy_apply=True,
        )
        filters_clause = scraper._build_filters()
        self.assertIn('start: "24h"', filters_clause)
        self.assertIn('"CF3CP"', filters_clause)
        self.assertIn('"DSQF7"', filters_clause)
        self.assertIn('indeedApplyScope', filters_clause)

    def test_scrape_page_non_ok_response_does_not_raise_name_error(self):
        """
        Verify HTTP errors on Indeed _scrape_page return empty results cleanly without NameError.
        """
        scraper = Indeed()
        scraper.scraper_input = ScraperInput(site_type=[Site.INDEED], country=Country.INDIA, search_term="go")
        scraper.api_country_code = "IN"
        scraper.base_url = "https://in.indeed.com"
        mock_response = Mock(ok=False, status_code=403, text="blocked")
        scraper.session = Mock()
        scraper.session.post.return_value = mock_response

        jobs, cursor = scraper._scrape_page(None)
        self.assertEqual(jobs, [])
        self.assertIsNone(cursor)
        self.assertNotIn("verify", scraper.session.post.call_args.kwargs)
        self.assertEqual(
            scraper.session.post.call_args.kwargs["headers"]["indeed-locale"],
            "en-IN",
        )

    def test_get_compensation_prefers_base_currency_and_preserves_cents(self):
        """
        Verify Indeed compensation uses baseSalary currencyCode when present and keeps float cents.
        """
        comp = get_compensation(
            {
                "currencyCode": "INR",
                "baseSalary": {"unitOfWork": "HOUR", "range": {"min": 450.25, "max": 600.75}},
                "estimated": {"currencyCode": "USD", "baseSalary": None},
            }
        )
        self.assertEqual(comp.currency, "INR")
        self.assertEqual(comp.min_amount, 450.25)
        self.assertEqual(comp.max_amount, 600.75)

    def test_remote_and_job_type_key_matching(self):
        """
        Verify Indeed remote_keys and job_type_keys resolve attributes regardless of locale label.
        """
        self.assertEqual(
            get_job_type([{"key": "CF3CP", "label": "Vollzeit"}]),
            [JobType.FULL_TIME],
        )
        self.assertTrue(
            is_job_remote(
                {"attributes": [{"key": "DSQF7", "label": "Télétravail"}], "location": {"formatted": {"long": "Paris"}}},
                "",
            )
        )
